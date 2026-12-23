"""压测执行编排。

职责边界：
- 主进程侧（被 views / 调度命令调用）：快照 → 前置校验 → 建执行 → 起子进程 → 停止
- 子进程侧（被 management command run_perf_execution 调用）：真正驱动引擎、落库、收尾

之所以用「子进程」而不是线程或 Celery：
1. 压测是 CPU/IO 双密集型，跑在 Django 进程内会直接拖垮平台自身的接口响应；
2. 平台不强依赖 Celery（api_testing 的定时任务也是命令行驱动），引入 broker 会抬高部署成本；
3. 独立进程可以被 SIGTERM 精确停止，并且进程崩溃不会带走整个 web 服务。
"""
import asyncio
import errno
import logging
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from urllib.parse import urlparse

from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.db import OperationalError, close_old_connections, connection, transaction
from django.utils import timezone

from apps.core.network import UnsafeOutboundURL, validate_outbound_url

logger = logging.getLogger(__name__)


def _close_stale_connections():
    """安全地关闭过期连接。

    设计给独立子进程（run_execution 由 manage.py run_perf_execution 驱动）在
    开跑前收敛陈旧连接。但若调用方仍持有活动事务（in_atomic_block=True，
    如被单元测试/内嵌调用包裹），此时关闭连接会摧毁调用方的事务状态，
    导致下一次查询报 'broken transaction'。因此仅在非事务块内才关闭。
    """
    if not connection.in_atomic_block:
        close_old_connections()


#: 子进程被判定为「僵尸」的心跳超时（秒）
HEARTBEAT_TIMEOUT = 90
#: 优雅停止后等待子进程退出的秒数，超时则 SIGKILL
STOP_GRACE_SECONDS = 15
STOP_FORCE_WAIT_SECONDS = 5
STOP_POLL_INTERVAL = 0.1

_WORKER_REAPER_LOCK = threading.Lock()
_WORKER_REAPER_PROCESSES = {}
_WORKER_REAPER_MONITOR = None
_WORKER_REAPER_WAKE = threading.Event()


def _finish_worker_reaping(process, state):
    state['exited'].set()
    with _WORKER_REAPER_LOCK:
        if _WORKER_REAPER_PROCESSES.get(process) is state:
            del _WORKER_REAPER_PROCESSES[process]


def _poll_worker_reaper_fallbacks():
    # Keep the parent-owned monitor available before and between child launches.
    # An idle monitor sleeps until a fallback is registered, without polling.
    while True:
        with _WORKER_REAPER_LOCK:
            _WORKER_REAPER_WAKE.clear()
            pending = [
                (process, state)
                for process, state in _WORKER_REAPER_PROCESSES.items()
                if state['fallback']
            ]

        for process, state in pending:
            try:
                returncode = process.poll()
            except Exception:  # noqa: BLE001 - keep the handle for the next nonblocking poll
                logger.exception('压测 worker pid=%s 的后台回收探测失败', process.pid)
                continue
            if returncode is not None:
                _finish_worker_reaping(process, state)
        _WORKER_REAPER_WAKE.wait(0.05 if pending else None)


def _ensure_worker_reaper_monitor():
    global _WORKER_REAPER_MONITOR

    _WORKER_REAPER_WAKE.set()
    with _WORKER_REAPER_LOCK:
        if (_WORKER_REAPER_MONITOR is not None
                and _WORKER_REAPER_MONITOR.is_alive()):
            return True
        for attempt in range(3):
            monitor = None
            try:
                monitor = threading.Thread(
                    target=_poll_worker_reaper_fallbacks,
                    name='perf-worker-reaper-fallback',
                    daemon=True,
                )
                _WORKER_REAPER_MONITOR = monitor
                monitor.start()
                return True
            except Exception:  # noqa: BLE001 - no child may launch without a live monitor
                if _WORKER_REAPER_MONITOR is monitor:
                    _WORKER_REAPER_MONITOR = None
                logger.exception('无法启动压测 worker 后台回收探测线程')
                if attempt < 2:
                    time.sleep(0.01)
        return False


def _wait_for_worker_exit(process, state):
    delay = 0.1
    while not state['exited'].is_set():
        try:
            process.wait()
        except Exception:  # noqa: BLE001 - retry and retain the Popen for reaping
            logger.exception('等待压测 worker pid=%s 退出失败，将重试', process.pid)
            with _WORKER_REAPER_LOCK:
                if _WORKER_REAPER_PROCESSES.get(process) is state:
                    state['fallback'] = True
            _ensure_worker_reaper_monitor()
            if state['exited'].wait(delay):
                return
            delay = min(delay * 2, 5.0)
        else:
            _finish_worker_reaping(process, state)
            return


def _start_worker_reaper(process):
    with _WORKER_REAPER_LOCK:
        state = {'exited': threading.Event(), 'fallback': False}
        _WORKER_REAPER_PROCESSES[process] = state
        retry_monitor = any(
            pending_state['fallback']
            for pending_process, pending_state in _WORKER_REAPER_PROCESSES.items()
            if pending_process is not process
        )

    if retry_monitor:
        _ensure_worker_reaper_monitor()

    for attempt in range(3):
        try:
            waiter = threading.Thread(
                target=_wait_for_worker_exit,
                args=(process, state),
                name=f'perf-worker-reaper-{process.pid}',
                daemon=True,
            )
            waiter.start()
            return
        except Exception:  # noqa: BLE001 - launch is still valid; try and then poll
            logger.exception('无法启动压测 worker pid=%s 的 wait 线程', process.pid)
            if attempt < 2:
                time.sleep(0.01)

    with _WORKER_REAPER_LOCK:
        if _WORKER_REAPER_PROCESSES.get(process) is state:
            state['fallback'] = True
    try:
        returncode = process.poll()
    except Exception:  # noqa: BLE001 - the monitor will retry this nonblocking probe
        logger.exception('压测 worker pid=%s 启动回收线程失败后探测异常', process.pid)
    else:
        if returncode is not None:
            _finish_worker_reaping(process, state)
            return
    _ensure_worker_reaper_monitor()


def _target_network_error(host):
    """Reject private, link-local, reserved, or unresolved targets."""
    if getattr(settings, 'PERF_ALLOW_PRIVATE_TARGETS', False):
        return None
    target_host = f'[{host}]' if ':' in str(host) and not str(host).startswith('[') else host
    try:
        validate_outbound_url(f'http://{target_host}', allow_private=False)
    except UnsafeOutboundURL as exc:
        return f'目标主机 {host} 已拒绝压测：{exc}'

    return None


# ====================================================================== #
# 快照
# ====================================================================== #
def build_snapshot(scenario):
    """把场景及其步骤冻结成执行快照。

    快照的意义：场景随时可能被改，但已产生的执行报告必须能复现当时的配置，
    否则历史对比就是在比两份不同的东西。
    """
    steps = []
    for step in scenario.steps.all().order_by('order', 'id'):
        steps.append({
            'id': step.id,
            'order': step.order,
            'name': step.name,
            'enabled': step.enabled,
            'method': step.method,
            'url': step.url,
            'headers': step.headers or {},
            'params': step.params or {},
            'body_type': step.body_type,
            'body': step.body or '',
            'files': _resolve_step_files(step.files or [], scenario.project_id),
            'extractors': step.extractors or [],
            'assertions': step.assertions or [],
            'think_time': step.think_time or {},
            'weight': step.weight,
            'is_setup': step.is_setup,
        })

    load_config = scenario.get_load_config()
    from ..engines.base import build_load_profile
    _, planned = build_load_profile(load_config)
    load_config['_planned_duration'] = round(planned, 2)

    return {
        'scenario_id': scenario.id,
        'scenario_name': scenario.name,
        'engine': scenario.engine,
        'load_config': load_config,
        'sla_config': scenario.sla_config or {},
        'variables': scenario.variables or [],
        'env_config': scenario.env_config or {},
        'runtime_config': scenario.get_runtime_config(),
        'steps': steps,
        'csv_data': _load_csv_data(scenario),
    }


def _resolve_step_files(file_items, project_id):
    """把步骤的 multipart 文件字段解析为引擎可直接消费的绝对路径。

    只认 file_id（服务端反查 PerfDataFile），绝不接受前端传路径，
    与 resolve_script_ref 同一安全思路；路径由服务端生成，子进程直接用。
    file_id 为空的占位项（导入自接口测试但未补传文件）不参与发送。
    """
    resolved = []
    for item in file_items or []:
        if not isinstance(item, dict):
            continue
        file_id = item.get('file_id')
        if not file_id:
            continue
        try:
            from ..models import PerfDataFile
            data_file = PerfDataFile.objects.filter(
                id=file_id, project_id=project_id, file_type='UPLOAD').first()
            if not data_file or not data_file.file:
                logger.warning('步骤文件字段 %s 引用的文件 %s 不存在', item.get('field'), file_id)
                continue
            resolved.append({
                'field': str(item.get('field') or ''),
                'path': data_file.file.path,
                'filename': str(item.get('filename') or data_file.name)[:200],
                'content_type': str(item.get('content_type')
                                    or (data_file.meta or {}).get('content_type')
                                    or 'application/octet-stream')[:100],
            })
        except Exception as exc:  # noqa: BLE001 - 单文件解析失败不阻断整体快照
            logger.warning('解析步骤文件字段 %s 失败: %s', item.get('field'), exc)
    return resolved


def _load_csv_data(scenario):
    """把场景变量里引用的 CSV 数据文件预加载成内存表。"""
    from .variables import load_csv_file

    data = {}
    for item in (scenario.variables or []):
        if (item.get('type') or '').upper() != 'CSV':
            continue
        file_id = item.get('data_file_id')
        if not file_id or str(file_id) in data:
            continue
        try:
            from ..models import PerfDataFile
            data_file = PerfDataFile.objects.filter(
                id=file_id, project=scenario.project_id).first()
            if not data_file or not data_file.file:
                continue
            # 快照要经 JSON 传给子进程，int key 会变成字符串，这里统一用 str key；
            # 同时 load_csv_file 返回的是 (rows, columns) 元组，必须转成 dict，
            # 否则运行时 data.get('rows') 直接 AttributeError。
            rows, columns = load_csv_file(data_file.file.path)
            data[str(file_id)] = {'rows': rows, 'columns': columns}
        except Exception as exc:  # noqa: BLE001 - 缺文件应在 preflight 提示，这里不炸
            logger.warning('加载 CSV 数据文件 %s 失败: %s', file_id, exc)
    return data


# ====================================================================== #
# 前置校验（preflight）
# ====================================================================== #
def preflight(scenario, load_config=None, script_ref=None):
    """压测前的安全与容量体检。

    返回 {'passed': bool, 'errors': [...], 'warnings': [...], 'estimated': {...}}

    errors 会阻断执行，warnings 只提示。这里刻意把「打到平台自己」
    这类误操作单独拎出来，因为一旦发生就是自己把自己压垮。

    script_ref 为脚本模式（{'mode': 'script', 'jmx_path': ...}）时走 _preflight_script：
    此时平台的 load_config 与步骤列表都不参与执行，真相全在 .jmx 里，
    继续按场景规则校验只会得出「没有步骤」这类误报。
    """
    if (script_ref or {}).get('mode') == 'script':
        return _preflight_script(scenario, script_ref)

    errors, warnings = [], []
    from ..models import PerfExecution
    cfg = dict(load_config or scenario.get_load_config())
    model = cfg.get('model', 'CONCURRENCY')

    # --- 步骤 ---
    steps = list(scenario.steps.filter(enabled=True))
    main_steps = [s for s in steps if not s.is_setup]
    if not main_steps:
        errors.append('场景没有启用的业务步骤，无法压测')

    # --- 步骤权重 ---
    # weight 字段目前所有引擎都不消费（业务步骤每轮按顺序等次执行），
    # 静默忽略会让用户误以为请求按权重分配、报告次数与预期对不上，这里显式提示。
    weighted = [s.name for s in steps if (s.weight or 1) != 1]
    if weighted:
        warnings.append(f'步骤「{"、".join(weighted)}」配置了权重，但当前所有引擎均按顺序等次执行业务步骤，'
                        f'权重不会生效（不影响每步骤被调用的次数）')

    # --- 压力参数 ---
    from ..engines.base import build_load_profile
    try:
        _, planned = build_load_profile(cfg)
    except Exception as exc:  # noqa: BLE001
        errors.append(f'压力策略配置非法：{exc}')
        planned = 0

    if planned <= 0:
        errors.append('压测时长必须大于 0')
    elif planned > settings.PERF_MAX_DURATION:
        errors.append(f'压测时长 {int(planned)}s 超过平台上限 {settings.PERF_MAX_DURATION}s')

    peak = _estimate_peak(cfg)
    if peak > settings.PERF_MAX_CONCURRENCY:
        errors.append(f'峰值并发 {peak} 超过平台上限 {settings.PERF_MAX_CONCURRENCY}')
    if model == 'RPS':
        target_rps = int(cfg.get('target_rps') or 0)
        if target_rps <= 0:
            errors.append('RPS 模式下目标 RPS 必须大于 0')
        elif target_rps > settings.PERF_MAX_TARGET_RPS:
            errors.append(f'目标 RPS {target_rps} 超过平台上限 {settings.PERF_MAX_TARGET_RPS}')
    if model == 'RAMPING' and not (cfg.get('stages') or []):
        errors.append('阶梯加压模式必须配置至少一个阶段')

    # --- 目标地址 ---
    base_url = ((scenario.env_config or {}).get('base_url') or '').strip()
    hosts = set()
    for step in steps:
        url = step.url or ''
        full = url if url.startswith(('http://', 'https://')) else f'{base_url.rstrip("/")}/{url.lstrip("/")}'
        if not url.startswith(('http://', 'https://')) and not base_url:
            errors.append(f'步骤「{step.name}」使用相对路径，但环境未配置 base_url')
            continue
        try:
            host = (urlparse(full).hostname or '').lower()
        except ValueError:
            errors.append(f'步骤「{step.name}」目标 URL 格式非法')
            continue
        if host:
            hosts.add(host)
            try:
                validate_outbound_url(
                    full,
                    allow_private=bool(getattr(settings, 'PERF_ALLOW_PRIVATE_TARGETS', False)),
                )
            except UnsafeOutboundURL as exc:
                errors.append(f'步骤「{step.name}」目标 URL 已拒绝：{exc}')

    forbidden = [h.lower() for h in (settings.PERF_FORBIDDEN_HOSTS or [])]
    for host in hosts:
        if any(host == f or host.endswith('.' + f) for f in forbidden):
            errors.append(f'目标主机 {host} 在平台禁止压测名单中')
    self_hosts = {h.lower() for h in (settings.ALLOWED_HOSTS or []) if h not in ('*', '')}
    hit_self = hosts & self_hosts
    if hit_self:
        warnings.append(f'目标主机 {", ".join(sorted(hit_self))} 疑似平台自身，'
                        f'压测可能导致平台服务不可用，请确认后再执行')

    # --- 并发执行数 ---
    running = PerfExecution.objects.filter(status__in=PerfExecution.ACTIVE_STATUSES).count()
    if running >= settings.PERF_MAX_CONCURRENT_EXECUTIONS:
        errors.append(f'当前已有 {running} 个压测在执行，'
                      f'达到平台上限 {settings.PERF_MAX_CONCURRENT_EXECUTIONS}，请稍后再试')
    if scenario.has_active_execution():
        errors.append('该场景已有正在执行的压测任务，请先停止或等待其结束')

    # --- CSV 变量 ---
    for item in (scenario.variables or []):
        if (item.get('type') or '').upper() == 'CSV' and not item.get('data_file_id'):
            errors.append(f'变量「{item.get("name")}」为 CSV 类型但未选择数据文件')

    # --- multipart 文件字段 ---
    # 已引用但文件丢失 → error（请求体会与用户预期不符）；
    # 导入自接口测试的占位（file_id 为空）→ warning（不阻断，仅提示未补传）。
    from ..models import PerfDataFile
    for step in steps:
        for item in (step.files or []):
            if not isinstance(item, dict) or not (item.get('field') or '').strip():
                continue
            file_id = item.get('file_id')
            if not file_id:
                warnings.append(f'步骤「{step.name}」的文件字段「{item.get("field")}」'
                                f'尚未上传文件，压测时不会携带该文件')
                continue
            exists = PerfDataFile.objects.filter(
                id=file_id, project_id=scenario.project_id, file_type='UPLOAD').exists()
            if not exists:
                errors.append(f'步骤「{step.name}」的文件字段「{item.get("field")}」'
                              f'引用的文件不存在或已被删除，请重新选择')

    # --- 引擎 ---
    if scenario.engine == 'LOCUST':
        from ..engines import locust_available
        if not locust_available():
            errors.append('Locust 引擎不可用，请先在服务器安装 locust 或改用内置引擎')
    elif scenario.engine == 'JMETER':
        from ..engines import jmeter_available
        if not jmeter_available():
            errors.append('JMeter 引擎不可用，请先在服务器安装 java + jmeter，'
                          '或设置环境变量 JMETER_BIN 指向 jmeter 可执行文件')

    # --- 引擎与压力模型兼容性 ---
    # Locust/JMeter 引擎只实现了固定并发模型：RAMPING/RPS/SPIKE 配置在执行时会被
    # 静默忽略（Locust 仍按固定并发、JMeter 仍生成普通线程组），导致报告的请求次数
    # 与并发数同用户输入严重不符。与其产出误导性结果，不如在预检直接拦截；
    # 脚本模式（上传 .jmx）走 _preflight_script，不受此限制。
    if scenario.engine in ('LOCUST', 'JMETER') and model != 'CONCURRENCY':
        engine_name = {'LOCUST': 'Locust', 'JMETER': 'JMeter'}[scenario.engine]
        model_name = {'RAMPING': '阶梯加压', 'RPS': '固定 RPS', 'SPIKE': '尖峰冲击'}.get(model, model)
        errors.append(f'{engine_name} 引擎目前仅支持「固定并发」压力模型（当前为{model_name}），'
                      f'请改用内置引擎，或将压力模型改为固定并发')

    # --- 容量预估 ---
    estimated_requests = int(peak * planned) if model != 'RPS' else int(
        int(cfg.get('target_rps') or 0) * planned)
    if estimated_requests > 2_000_000:
        warnings.append(f'预计产生约 {estimated_requests:,} 次请求，'
                        f'原始明细文件可能达数百 MB，请关注磁盘空间')
    # 内置/Locust 单机能力有限；JMeter 依赖 JVM 与机器配置，不在 preflight 判定上限
    if scenario.engine in ('BUILTIN', 'LOCUST') and peak > 800:
        warnings.append(f'峰值并发 {peak} 已接近单机内置/Locust 引擎能力上限，'
                        f'实测 TPS 可能受压力机自身 CPU 限制，建议关注报告中的压力机水位')

    return {
        'passed': not errors,
        'errors': errors,
        'warnings': warnings,
        'estimated': {
            'peak_concurrency': peak,
            'planned_duration': round(planned, 2),
            'estimated_requests': estimated_requests,
            'target_hosts': sorted(hosts),
            'step_count': len(main_steps),
        },
    }


def _preflight_script(scenario, script_ref):
    """脚本模式的体检：护栏改成从 .jmx 里读线程组，而不是读平台 load_config。

    如果这里不解析脚本，平台就彻底失去了并发/时长/禁压主机三道护栏——
    用户上传一个 5000 线程直压生产库的 .jmx，平台会一路放行。
    脚本里用 ${__P(...)} 参数化的部分无法静态求值，降级为 warning 而非 error，
    否则所有参数化脚本都会被一刀切拒绝。
    """
    from ..models import PerfExecution
    from . import jmx_inspect

    errors, warnings = [], []

    if scenario.engine != 'JMETER':
        errors.append('仅 JMeter 引擎支持上传脚本模式')

    from ..engines import jmeter_available
    if not jmeter_available():
        errors.append('JMeter 引擎不可用，请先在服务器安装 java + jmeter，'
                      '或设置环境变量 JMETER_BIN 指向 jmeter 可执行文件')

    jmx_path = (script_ref or {}).get('jmx_path')
    meta = jmx_inspect.inspect_jmx_file(jmx_path)
    if not meta.get('valid'):
        errors.append(meta.get('error') or '.jmx 解析失败')
        peak, planned, hosts = 0, 0, []
    else:
        peak = meta.get('total_threads')
        planned = meta.get('max_duration')
        hosts = meta.get('hosts') or []
        dynamic_hosts = meta.get('dynamic_hosts') or []
        if dynamic_hosts:
            errors.append('脚本包含无法静态验证的动态目标主机：'
                          f'{", ".join(dynamic_hosts[:10])}；请使用固定、可验证的主机')
        if peak is None:
            warnings.append('脚本线程数使用了 ${__P(...)} 等动态表达式，'
                            '平台无法静态校验并发上限，请自行确认不会超过 '
                            f'{settings.PERF_MAX_CONCURRENCY}')
            peak = 0
        elif peak > settings.PERF_MAX_CONCURRENCY:
            errors.append(f'脚本线程总数 {peak} 超过平台上限 {settings.PERF_MAX_CONCURRENCY}')

        if not planned:
            warnings.append('脚本未启用调度器（scheduler）或未设置 duration，'
                            '压测将按循环次数自行结束，平台时长上限无法生效')
            planned = 0
        elif planned > settings.PERF_MAX_DURATION:
            errors.append(f'脚本压测时长 {planned}s 超过平台上限 {settings.PERF_MAX_DURATION}s')

        forbidden = [h.lower() for h in (settings.PERF_FORBIDDEN_HOSTS or [])]
        for host in hosts:
            if any(host == f or host.endswith('.' + f) for f in forbidden):
                errors.append(f'脚本目标主机 {host} 在平台禁止压测名单中')
            network_error = _target_network_error(host)
            if network_error:
                errors.append(network_error)
        self_hosts = {h.lower() for h in (settings.ALLOWED_HOSTS or []) if h not in ('*', '')}
        hit_self = set(hosts) & self_hosts
        if hit_self:
            warnings.append(f'脚本目标主机 {", ".join(sorted(hit_self))} 疑似平台自身，'
                            f'压测可能导致平台服务不可用，请确认后再执行')
        if not hosts:
            warnings.append('未能从脚本中静态解析出目标主机（可能全部使用变量），'
                            '平台无法校验禁压名单，请自行确认压测目标')
        for ds in (meta.get('csv_datasets') or []):
            fname = ds.get('filename') or ''
            if fname and not os.path.isabs(fname):
                warnings.append(f'脚本引用了相对路径的 CSV 数据集「{fname}」，'
                                f'执行时工作目录可能不同导致读取失败，建议改为绝对路径')

    # --- 并发执行数（与场景模式共用同一套闸门）---
    running = PerfExecution.objects.filter(status__in=PerfExecution.ACTIVE_STATUSES).count()
    if running >= settings.PERF_MAX_CONCURRENT_EXECUTIONS:
        errors.append(f'当前已有 {running} 个压测在执行，'
                      f'达到平台上限 {settings.PERF_MAX_CONCURRENT_EXECUTIONS}，请稍后再试')
    if scenario.has_active_execution():
        errors.append('该场景已有正在执行的压测任务，请先停止或等待其结束')

    return {
        'passed': not errors,
        'errors': errors,
        'warnings': warnings,
        'estimated': {
            'peak_concurrency': peak,
            'planned_duration': round(float(planned or 0), 2),
            'estimated_requests': int(peak * (planned or 0)),
            'target_hosts': sorted(hosts),
            'step_count': meta.get('sampler_count', 0) if meta.get('valid') else 0,
            'mode': 'script',
            'script_name': (script_ref or {}).get('data_file_name', ''),
        },
    }


def _estimate_peak(cfg):
    model = cfg.get('model', 'CONCURRENCY')
    if model == 'RAMPING':
        return max([int(s.get('target') or 0) for s in (cfg.get('stages') or [])] or [0])
    if model == 'SPIKE':
        return max(int(cfg.get('spike_concurrency') or 0), int(cfg.get('baseline_concurrency') or 0))
    if model == 'RPS':
        cap = int(cfg.get('max_concurrency') or 0)
        return cap if cap > 0 else int(cfg.get('target_rps') or 0)
    return max(int(cfg.get('concurrency') or 0), 0)


# ====================================================================== #
# 主进程侧：创建 + 拉起
# ====================================================================== #
def artifact_dir_for(execution_id):
    return os.path.join('perf-testing', 'executions', str(execution_id))


def abs_artifact_dir(execution):
    return os.path.join(settings.MEDIA_ROOT, execution.artifact_dir or artifact_dir_for(execution.id))


def create_execution(scenario, user=None, trigger_type='MANUAL', scheduled_task=None,
                     script_ref=None):
    """创建执行记录并冻结快照（不启动子进程）。

    script_ref: 引擎执行模式与脚本引用，形如
        {'mode': 'script', 'data_file_id': 12, 'data_file_name': 'plan.jmx',
         'jmx_path': '<MEDIA_ROOT>/perf-testing/datafiles/202607/plan.jmx'}
    jmx_path 必须由 views.resolve_script_ref 从 PerfDataFile 反查得到，
    禁止直接采信调用方传入的路径（详见该函数的安全说明）。
    为空字典时引擎按「场景生成」模式工作（JMETER 由步骤现场生成 .jmx）。
    """
    from ..models import PerfExecution

    snapshot = build_snapshot(scenario)
    execution = PerfExecution.objects.create(
        scenario=scenario,
        project=scenario.project,
        execution_no=PerfExecution.generate_execution_no(),
        trigger_type=trigger_type,
        scheduled_task=scheduled_task,
        status='PENDING',
        load_snapshot=snapshot['load_config'],
        steps_snapshot=snapshot['steps'],
        script_ref=script_ref or {},
        executed_by=user if (user and getattr(user, 'is_authenticated', False)) else None,
        worker_host=_hostname(),
    )
    execution.artifact_dir = artifact_dir_for(execution.id)
    execution.save(update_fields=['artifact_dir'])
    os.makedirs(abs_artifact_dir(execution), exist_ok=True)
    return execution


def spawn_execution(execution):
    """启动独立子进程执行压测。

    start_new_session=True 让子进程脱离 Django 的进程组：
    否则 Ctrl+C 关掉 runserver 会连带把正在跑的压测一起杀掉，
    执行记录会永远卡在 RUNNING。
    """
    log_path = os.path.join(abs_artifact_dir(execution), 'run.log')
    os.makedirs(os.path.dirname(log_path), exist_ok=True)

    manage_py = os.path.join(settings.BASE_DIR, 'manage.py')
    cmd = [sys.executable, manage_py, 'run_perf_execution', str(execution.id)]

    # 强制子进程 stdout/stderr 用 UTF-8：Windows 默认 cp936(GBK)，而 run_log 接口
    # 与报告页面按 UTF-8 读取，中文日志会全部变成乱码（历史缺陷）。
    child_env = dict(os.environ)
    child_env['PYTHONIOENCODING'] = 'utf-8'
    child_env['PYTHONUTF8'] = '1'

    try:
        if not _ensure_worker_reaper_monitor():
            raise RuntimeError('无法启动压测 worker 回收线程，未创建子进程')
        with open(log_path, 'ab') as log_fh:
            proc = subprocess.Popen(
                cmd,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                cwd=str(settings.BASE_DIR),
                env=child_env,
            )
    except Exception as exc:  # noqa: BLE001
        execution.status = 'FAILED'
        execution.error_message = f'子进程启动失败：{exc}'
        execution.end_time = timezone.now()
        execution.save(update_fields=['status', 'error_message', 'end_time'])
        raise

    try:
        execution.process_pid = proc.pid
        execution.heartbeat_at = timezone.now()
        execution.save(update_fields=['process_pid', 'heartbeat_at'])
    finally:
        _start_worker_reaper(proc)
    logger.info('压测 %s 子进程已启动 pid=%s', execution.execution_no, proc.pid)
    return execution


def lock_execution_admission():
    """Acquire the shared DB admission lock before checking or changing script use."""
    from django.db.models import F
    from ..models import PerfExecutionAdmission

    if connection.vendor == 'sqlite':
        # SQLite ignores SELECT FOR UPDATE; a write acquires its database lock
        # before the capacity count, serializing concurrent admission attempts.
        updated = PerfExecutionAdmission.objects.filter(pk='global').update(
            generation=F('generation') + 1)
        if not updated:
            PerfExecutionAdmission.objects.get_or_create(pk='global')
            updated = PerfExecutionAdmission.objects.filter(pk='global').update(
                generation=F('generation') + 1)
        if not updated:
            raise RuntimeError('压测执行准入锁尚未初始化，请先执行数据库迁移')
    else:
        # A flush/restore can leave the singleton missing even with the schema
        # up to date. The PK serializes concurrent inserts. Both the initial
        # lookup and get_or_create's collision retry must use a locking read;
        # a newly inserted row is held by the caller's admission transaction.
        PerfExecutionAdmission.objects.select_for_update().get_or_create(pk='global')


def _refresh_script_ref(scenario, script_ref):
    """Rebuild a resolved script reference from its current database file row."""
    if script_ref is None:
        raw = None
    elif not script_ref:
        return {}, None
    elif isinstance(script_ref, dict):
        raw = dict(script_ref)
        if raw.get('mode') == 'script':
            raw = {'mode': 'script', 'data_file_id': raw.get('data_file_id')}
    else:
        raw = script_ref

    # Keep path validation in the same place as the API boundary; callers never
    # get to preserve a path resolved before acquiring the admission lock.
    from ..views import resolve_script_ref
    return resolve_script_ref(scenario, raw)


def _normalize_unified_execution(unified_execution):
    if unified_execution is None:
        return None
    if not isinstance(unified_execution, dict) or set(unified_execution) != {
        'job_id', 'attempt_id', 'worker_claim_id',
    }:
        raise ValueError('invalid trusted unified execution callback')
    values = {}
    for field in ('job_id', 'attempt_id'):
        value = unified_execution[field]
        if isinstance(value, bool):
            raise ValueError('invalid trusted unified execution callback')
        try:
            values[field] = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError('invalid trusted unified execution callback') from exc
        if values[field] < 1:
            raise ValueError('invalid trusted unified execution callback')
    claim_id = str(unified_execution['worker_claim_id'] or '').strip()
    if not claim_id:
        raise ValueError('invalid trusted unified execution callback')
    values['worker_claim_id'] = claim_id
    return values


def start_execution(scenario, user=None, trigger_type='MANUAL', skip_preflight=False,
                    scheduled_task=None, script_ref=None, unified_execution=None):
    """Validate and reserve one execution under the shared admission lock."""
    from ..models import PerfExecution, PerfScenario

    trusted_callback = _normalize_unified_execution(unified_execution)

    if user is not None and getattr(user, 'is_authenticated', False):
        from ..access import can_access_project
        if not can_access_project(user, scenario.project):
            return None, {
                'passed': False,
                'errors': ['无权执行该性能项目'],
                'warnings': [],
                'estimated': {},
            }

    for attempt in range(100):
        try:
            with transaction.atomic():
                lock_execution_admission()
                current_scenario = PerfScenario.objects.select_related('project').get(pk=scenario.pk)
                if user is not None and getattr(user, 'is_authenticated', False):
                    from ..access import can_access_project
                    if not can_access_project(user, current_scenario.project):
                        return None, {
                            'passed': False,
                            'errors': ['无权执行该性能项目'],
                            'warnings': [],
                            'estimated': {},
                        }

                current_script_ref, script_error = _refresh_script_ref(
                    current_scenario, script_ref)
                if script_error:
                    check = {
                        'passed': False,
                        'errors': [script_error],
                        'warnings': [],
                        'estimated': {},
                    }
                    return None, check
                if trusted_callback is not None:
                    current_script_ref = dict(current_script_ref or {})
                    current_script_ref['unified_execution'] = {
                        **trusted_callback, 'callback_state': 'pending',
                    }

                # Both the uploaded path and its JMeter preflight must reflect
                # the data-file row protected by this same admission lock.
                check = preflight(current_scenario, script_ref=current_script_ref)
                if not skip_preflight and not check['passed']:
                    return None, check

                running = PerfExecution.objects.filter(
                    status__in=PerfExecution.ACTIVE_STATUSES).count()
                errors = []
                if running >= settings.PERF_MAX_CONCURRENT_EXECUTIONS:
                    errors.append(f'当前已有 {running} 个压测在执行，'
                                  f'达到平台上限 {settings.PERF_MAX_CONCURRENT_EXECUTIONS}，请稍后再试')
                if current_scenario.has_active_execution():
                    errors.append('该场景已有正在执行的压测任务，请先停止或等待其结束')
                if errors:
                    check = dict(check)
                    check['passed'] = False
                    check['errors'] = list(check.get('errors') or []) + errors
                    return None, check

                # The committed PENDING execution is the reservation visible to
                # all workers. Spawn after commit so the child can read its row.
                execution = create_execution(
                    current_scenario, user=user, trigger_type=trigger_type,
                    scheduled_task=scheduled_task, script_ref=current_script_ref)
            break
        except OperationalError as exc:
            locked_sqlite = connection.vendor == 'sqlite' and 'locked' in str(exc).lower()
            if not locked_sqlite or attempt == 99:
                raise
            # Shared-cache SQLite reports SQLITE_LOCKED immediately rather than
            # honoring busy_timeout. Retry the whole transaction after its peer
            # commits; the next count then observes that peer's reservation.
            time.sleep(0.01)

    transaction.on_commit(lambda: spawn_execution(execution))
    return execution, check


def debug_run(scenario, max_steps=50):
    """调试模式：1 并发跑 1 轮，同步返回每步的请求/响应明细，不落执行记录。

    正式加压前先让用户确认"脚本本身是通的"，否则很容易压了 10 分钟才发现
    全是 401，白白浪费一次压测窗口。按场景所选引擎分发：JMETER 仅做 .jmx 生成与
    XML 合法性校验（不真正发起压测），BUILTIN/LOCUST 走内置 asyncio 真实发 1 个请求。
    """
    snapshot = build_snapshot(scenario)
    # 调试不看压力策略，只关心请求本身是否正确
    snapshot['load_config'] = dict(snapshot.get('load_config') or {})

    engine = scenario.engine or 'BUILTIN'
    if engine == 'JMETER':
        from ..engines import jmeter_debug_run
        result = jmeter_debug_run(snapshot, max_steps=max_steps)
        return {
            'scenario_id': scenario.id,
            'scenario_name': scenario.name,
            'engine': engine,
            'passed': result.get('passed', False),
            'jmx_valid': result.get('jmx_valid', False),
            'total_steps': len(result.get('steps', [])),
            'failed_count': len([i for i in result.get('steps', []) if not i.get('ok')]),
            'error': result.get('error', ''),
            'steps': result.get('steps', []),
        }

    # 内置 / Locust：真实发 1 个请求，验证 URL/鉴权/断言是否通畅
    import asyncio

    from ..engines.builtin import debug_run as _engine_debug_run

    started = time.time()
    results = asyncio.run(_engine_debug_run(snapshot, max_steps=max_steps))
    return {
        'scenario_id': scenario.id,
        'scenario_name': scenario.name,
        'engine': engine,
        'total_steps': len(results),
        'passed': all(item.get('success') for item in results) if results else False,
        'failed_count': len([i for i in results if not i.get('success')]),
        'elapsed_ms': round((time.time() - started) * 1000, 2),
        'steps': results,
    }


def stop_execution(execution, graceful=True):
    """Stop only this execution's verified worker session and finalize after it empties."""
    from ..models import PerfExecution

    if execution.status in PerfExecution.FINAL_STATUSES:
        return False, '执行已结束，无需停止'

    pid = execution.process_pid
    process = None
    process_state = None
    if (execution.worker_host or '').casefold() != _hostname().casefold():
        return False, '执行工作机与当前工作机不一致，拒绝终止该进程'
    if pid is not None:
        process, process_state = _get_owned_worker_process(execution)
        if process_state == 'unverified':
            return False, '无法验证子进程归属，未发送停止信号'
        if process_state == 'mismatch':
            return False, 'PID 当前不属于此压测执行，未发送停止信号'

    if not _mark_stop_requested(execution, pid):
        return False, '执行状态或 PID 已变化，请刷新后重试'

    if pid is None:
        return False, '子进程 PID 尚未确认，执行保持停止中，请稍后重试'

    if process_state == 'exited':
        empty, error = _process_group_is_empty(pid)
        if error:
            return False, f'无法确认已退出工作进程的进程组：{error}'
        if empty:
            if _finalize_stopped(execution, pid, '压测工作进程及其进程组已退出'):
                return True, '压测工作进程及其进程组已退出'
            return _stop_race_result(execution)
        # A persisted numeric PGID is not a live ownership proof: after an old
        # session disappears the OS may reuse its leader PID for another group.
        # Only this call's verified live worker may authorize group signals.
        return False, '工作进程已退出且进程组仍存在，无法重新验证归属，执行保持停止中'
    else:
        if process is None:
            return False, '无法验证压测工作进程，执行保持停止中'

        process_group, error = _owned_worker_process_group(process)
        if error:
            return False, f'无法验证压测工作进程组，未发送停止信号：{error}'
    try:
        if not _signal_owned_process_group(process_group, force=not graceful):
            return False, '停止压测进程组时信号失败，执行保持停止中'

        timeout = STOP_GRACE_SECONDS if graceful else STOP_FORCE_WAIT_SECONDS
        exited, error = _wait_for_process_group_exit(process_group, timeout)
        if error:
            return False, f'无法确认压测进程组已退出，执行保持停止中：{error}'

        message = '压测已优雅停止' if graceful else '压测进程组已强制终止'
        if graceful and not exited:
            if not _signal_owned_process_group(process_group, force=True):
                return False, '强制停止压测进程组时信号失败，执行保持停止中'
            exited, error = _wait_for_process_group_exit(process_group, STOP_FORCE_WAIT_SECONDS)
            if error:
                return False, f'无法确认强制停止后的进程组已退出，执行保持停止中：{error}'
            message = '压测进程组已强制终止'

        if not exited:
            return False, f'停止信号已发送，但压测进程组仍有进程运行（worker {pid}）'

        if _finalize_stopped(execution, pid, message):
            return True, message
        return _stop_race_result(execution)
    finally:
        close = getattr(process_group, 'close', None)
        if close is not None:
            close()


class _OwnedWorkerGroup(int):
    """A numeric observation boundary with identity-bound pidfds for actions."""

    def __new__(cls, group, worker):
        value = int.__new__(cls, group)
        value.worker = worker
        value.targets = {}
        return value

    def close(self):
        targets = list(self.targets.values())
        self.targets.clear()
        for _process, descriptor in targets:
            try:
                os.close(descriptor)
            except OSError:
                pass


def _worker_identity_current(process):
    # psutil.is_running checks the cached PID/create-time pair for PID reuse.
    try:
        import psutil
        return bool(process.is_running() and process.status() != psutil.STATUS_ZOMBIE)
    except Exception:  # noqa: BLE001 - unknown identity must never authorize a signal
        return False


def _pidfd_stop_available():
    return (os.name == 'posix' and hasattr(os, 'killpg')
            and hasattr(os, 'pidfd_open') and hasattr(signal, 'pidfd_send_signal'))


def _group_owner_current(group):
    worker = group.worker
    try:
        return (_worker_identity_current(worker)
                and os.getpgid(worker.pid) == int(group)
                and os.getsid(worker.pid) == int(group)
                and _worker_identity_current(worker))
    except Exception:  # noqa: BLE001 - group membership must be proven
        return False


def _capture_owned_pidfds(group):
    """Capture handles, then validate identities: later PID reuse cannot retarget them."""
    if not _group_owner_current(group):
        return False
    try:
        processes = [group.worker, *group.worker.children(recursive=True)]
        for process in processes:
            created = process.create_time()
            if not isinstance(created, (int, float)) or isinstance(created, bool) or created <= 0:
                return False
            identity = (process.pid, created)
            if identity in group.targets:
                continue
            descriptor = os.pidfd_open(process.pid, 0)
            accepted = False
            try:
                # This check is AFTER pidfd_open: a reused PID cannot pass the
                # original psutil object's creation-time identity check. Once
                # accepted, the fd refers to that kernel process, even if its
                # numeric PID/PGID is reused before the eventual signal.
                accepted = (_worker_identity_current(process)
                            and os.getpgid(process.pid) == int(group)
                            and os.getsid(process.pid) == int(group)
                            and _worker_identity_current(process))
                if not accepted:
                    return False
                group.targets[identity] = (process, descriptor)
            finally:
                if not accepted:
                    os.close(descriptor)
        return _group_owner_current(group)
    except Exception:  # noqa: BLE001 - incomplete capture must not authorize a stop
        return False


def _owned_worker_process_group(process):
    """Bind a session observation boundary and atomic Linux process handles."""
    if not _pidfd_stop_available():
        return None, '当前平台无法安全管理进程组（缺少 Linux pidfd）'
    if not _worker_identity_current(process):
        return None, '工作进程身份已失效，拒绝验证复用的 PID'
    try:
        pid = int(process.pid)
        if pid <= 1 or os.getpgid(pid) != pid or os.getsid(pid) != pid:
            return None, '工作进程不是其独立会话及进程组的组长'
        group = _OwnedWorkerGroup(pid, process)
        if not _capture_owned_pidfds(group):
            group.close()
            return None, '无法绑定工作进程及子进程的 pidfd，未发送停止信号'
        return group, None
    except Exception as exc:  # noqa: BLE001 - uncertain ownership is not a signal boundary
        return None, str(exc)


def _signal_owned_process_group(process_group, force=False):
    """Only pidfd_send_signal may act; killpg is reserved for signal-0 probes."""
    if not _pidfd_stop_available() or not isinstance(process_group, _OwnedWorkerGroup):
        return False
    # New handles require a fresh live owner. Already accepted pidfds remain
    # bound to the original kernel processes even after that owner exits or
    # membership changes; force escalation must still reach known children.
    if _group_owner_current(process_group):
        _capture_owned_pidfds(process_group)
    if not process_group.targets:
        return False
    failed = False
    for process, descriptor in reversed(list(process_group.targets.values())):
        try:
            signal.pidfd_send_signal(descriptor, signal.SIGKILL if force else signal.SIGTERM)
        except ProcessLookupError:
            continue
        except OSError as exc:
            if exc.errno != errno.ESRCH:
                logger.warning('压测进程 pid=%s 的 pidfd 信号失败: %s', process.pid, exc)
                failed = True
    return not failed


def _process_group_is_empty(process_group):
    """Probe group existence without signaling; permission/errors are inconclusive."""
    if os.name != 'posix' or not hasattr(os, 'killpg'):
        return False, '当前平台无法安全确认进程组为空'

    try:
        os.killpg(process_group, 0)
    except ProcessLookupError:
        return True, None
    except OSError as exc:
        if exc.errno == errno.ESRCH:
            return True, None
        return False, str(exc)
    return False, None


def _captured_pidfds_exited(process_group):
    """An empty numeric group cannot prove a captured, moved process exited."""
    if not isinstance(process_group, _OwnedWorkerGroup) or not process_group.targets:
        return False
    try:
        import select
        readable = getattr(select, 'POLLIN', 1) | getattr(select, 'POLLHUP', 16)
        errors = getattr(select, 'POLLERR', 8) | getattr(select, 'POLLNVAL', 32)
        for _process, descriptor in process_group.targets.values():
            observer = select.poll()
            observer.register(descriptor, readable)
            events = observer.poll(0)
            if not any(mask & readable and not mask & errors for _fd, mask in events):
                return False
        return True
    except Exception:  # noqa: BLE001 - unknown handle state is not exit confirmation
        return False


def _wait_for_process_group_exit(process_group, timeout):
    """Confirm captured kernel processes and inherited group members have exited."""
    deadline = time.monotonic() + max(float(timeout), 0)
    while True:
        empty, error = _process_group_is_empty(process_group)
        if error:
            return False, error
        if empty and _captured_pidfds_exited(process_group):
            return True, None

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False, None
        time.sleep(min(STOP_POLL_INTERVAL, remaining))


def _get_owned_worker_process(execution):
    """Return a psutil handle only when host, command, and execution ID match."""
    try:
        import psutil
    except ImportError:
        return None, 'unverified'

    try:
        process = psutil.Process(execution.process_pid)
        command = [str(part) for part in process.cmdline()]
    except psutil.NoSuchProcess:
        return None, 'exited'
    except (psutil.AccessDenied, OSError):
        return None, 'unverified'

    expected_executable = os.path.normcase(os.path.basename(sys.executable))
    if not command or os.path.normcase(os.path.basename(command[0])) != expected_executable:
        return None, 'mismatch'
    expected_manage = os.path.normcase(os.path.abspath(os.path.join(settings.BASE_DIR, 'manage.py')))
    execution_id = str(execution.pk)
    for index in range(len(command) - 2):
        script = os.path.normcase(os.path.abspath(command[index]))
        if (script == expected_manage
                and command[index + 1] == 'run_perf_execution'
                and command[index + 2] == execution_id):
            return process, 'owned'
    return None, 'mismatch'


def _stop_filter(execution, pid, statuses):
    from ..models import PerfExecution

    criteria = {'pk': execution.pk, 'status__in': statuses}
    if pid is None:
        criteria['process_pid__isnull'] = True
    else:
        criteria['process_pid'] = pid
    return PerfExecution.objects.filter(**criteria)


def _mark_stop_requested(execution, pid):
    from ..models import PerfExecution

    updated = _stop_filter(execution, pid, PerfExecution.ACTIVE_STATUSES).update(status='STOPPING')
    if updated:
        execution.status = 'STOPPING'
        return True
    execution.refresh_from_db()
    return False


def _finalize_stopped(execution, pid, message):
    from ..models import PerfExecution

    ended = timezone.now()
    duration = round((ended - execution.start_time).total_seconds(), 2) if execution.start_time else 0
    updated = PerfExecution.objects.filter(
        pk=execution.pk, status='STOPPING',
        **({'process_pid__isnull': True} if pid is None else {'process_pid': pid}),
    ).update(status='STOPPED', end_time=ended, duration=duration, heartbeat_at=ended)
    if not updated:
        execution.refresh_from_db()
        return False

    execution.status = 'STOPPED'
    execution.end_time = ended
    execution.duration = duration
    execution.heartbeat_at = ended
    push_update(execution.pk, {
        'status': 'STOPPED', 'message': message, 'finished': True,
        'sla_result': execution.sla_result,
    })
    return True


def _stop_race_result(execution):
    from ..models import PerfExecution

    if execution.status in PerfExecution.FINAL_STATUSES:
        return True, '执行已由工作进程完成'
    return False, '执行状态或 PID 已变化，请刷新后重试'


def _current_worker_queryset(execution, statuses):
    from django.db.models import Q
    from ..models import PerfExecution

    return PerfExecution.objects.filter(
        pk=execution.pk, status__in=statuses,
    ).filter(Q(process_pid=os.getpid()) | Q(process_pid__isnull=True))


def _finalize_orphan(execution, status, message):
    from ..models import PerfExecution

    ended = timezone.now()
    duration = round((ended - execution.start_time).total_seconds(), 2) if execution.start_time else execution.duration
    updated = _current_worker_queryset(execution, PerfExecution.ACTIVE_STATUSES).update(
        status=status,
        error_message=(execution.error_message or '') + message,
        end_time=ended,
        duration=duration,
    )
    if not updated:
        execution.refresh_from_db()
        return False
    execution.status = status
    execution.error_message = (execution.error_message or '') + message
    execution.end_time = ended
    execution.duration = duration
    return True


def _pid_alive(pid):
    if not pid:
        return False
    try:
        import psutil
        return psutil.pid_exists(pid)
    except ImportError:
        try:
            os.kill(pid, 0)
            return True
        except (ProcessLookupError, PermissionError):
            return False
        except OSError:
            return False


def _hostname():
    try:
        import socket
        return socket.gethostname()[:100]
    except Exception:  # noqa: BLE001
        return ''


# ====================================================================== #
# WebSocket 推送
#
# 这里必须异步化，教训来自实测：Redis 未启动时 channels_redis 的
# group_send 会阻塞约 40 秒才抛错。如果直接在采样回调里同步调用，
# 一次 6 秒的压测会被拖成 4 分钟，而且拖慢的是"发压侧"，
# 采出来的 TPS 数据直接失真 —— 监控通道绝不能反过来影响被监控对象。
#
# 方案：单后台守护线程 + 有界队列 + 熔断。
# - 队列满 → 直接丢最旧的（实时曲线丢几个点无所谓，前端会轮询兜底）
# - 连续失败 3 次 → 整个进程内熔断，后续推送变成空操作
# ====================================================================== #
_PUSH_QUEUE_SIZE = 200
_PUSH_FAILURE_THRESHOLD = 3
_PUSH_SLOW_SECONDS = 3.0


class _PushWorker:
    """把 WebSocket 推送搬到后台线程，保证发压主线程永不阻塞。"""

    def __init__(self):
        self._queue = None
        self._thread = None
        self._lock = threading.Lock()
        self._failures = 0
        self._disabled = False
        self._warned = False

    def _ensure_started(self):
        if self._thread is not None:
            return
        with self._lock:
            if self._thread is not None:
                return
            self._queue = queue.Queue(maxsize=_PUSH_QUEUE_SIZE)
            self._thread = threading.Thread(
                target=self._loop, name='perf-ws-push', daemon=True)
            self._thread.start()

    def submit(self, execution_id, payload):
        if self._disabled:
            return
        self._ensure_started()
        item = (execution_id, payload)
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            # 丢最旧的一条，保证最新状态优先送达
            try:
                self._queue.get_nowait()
                self._queue.task_done()
                self._queue.put_nowait(item)
            except (queue.Empty, queue.Full):
                pass

    def flush(self, timeout=3.0):
        """收尾时给终态推送一个有界的送达机会，超时即放弃。"""
        if self._disabled or self._queue is None:
            return
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._queue.unfinished_tasks == 0:
                return
            time.sleep(0.05)

    # ------------------------------------------------------------------ #
    def _loop(self):
        while True:
            execution_id, payload = self._queue.get()
            try:
                if not self._disabled:
                    self._send(execution_id, payload)
            finally:
                self._queue.task_done()

    def _send(self, execution_id, payload):
        started = time.time()
        try:
            from asgiref.sync import async_to_sync
            from channels.layers import get_channel_layer

            layer = get_channel_layer()
            if layer is None:
                self._trip('channel layer 未配置')
                return
            async_to_sync(layer.group_send)(
                f'perf_execution_{execution_id}',
                {'type': 'execution_update', **payload},
            )
            self._failures = 0
            if time.time() - started > _PUSH_SLOW_SECONDS:
                logger.warning('WebSocket 推送耗时 %.1fs，channel layer 可能不健康',
                               time.time() - started)
        except Exception as exc:  # noqa: BLE001 - 推送失败绝不能影响压测
            self._failures += 1
            logger.debug('WebSocket 推送失败(%s/%s): %s',
                         self._failures, _PUSH_FAILURE_THRESHOLD, exc)
            if self._failures >= _PUSH_FAILURE_THRESHOLD:
                self._trip(str(exc))

    def _trip(self, reason):
        self._disabled = True
        if not self._warned:
            self._warned = True
            logger.warning('WebSocket 推送已熔断（前端将降级为轮询）：%s', reason)
        # 熔断后清空积压，避免后台线程继续消费无效任务
        try:
            while True:
                self._queue.get_nowait()
                self._queue.task_done()
        except queue.Empty:
            pass


_push_worker = _PushWorker()


def push_update(execution_id, payload):
    """向 WebSocket 组推送执行更新（非阻塞）。

    channels 不可用 / Redis 不通时静默熔断，前端降级为轮询 /realtime/。
    """
    _push_worker.submit(execution_id, payload)


def flush_push_updates(timeout=3.0):
    """等待推送队列排空（有界），用于执行收尾。"""
    _push_worker.flush(timeout=timeout)


# ====================================================================== #
# 采样点落库：独立后台线程
#
# 教训（实测 + 线上日志）：BUILTIN 引擎以 asyncio.run 驱动，on_sample 回调
# 跑在事件循环所在线程里。Django 禁止在异步上下文中同步访问数据库
# （SynchronousOnlyOperation: "You cannot call this from an async context"），
# 直接 bulk_create 会被拦截，采样点全丢、时序曲线为空（与历史缺陷同源）。
#
# 方案：与 WS 推送一致，落库也搬到独立后台线程；事件循环只负责攒批并交付，
# 绝不碰 DB。交付的是独立列表（调用方立即换一个新列表），避免多线程竞争
# pending。队列满丢最旧一批；终态时 flush 有界等待排空。
#
# 门控与 Django 自身保持一致：仅当「处于异步上下文 且 未设置
# DJANGO_ALLOW_ASYNC_UNSAFE」时才走后台线程；其余情况（同步上下文，或测试
# 环境放开 ALLOW_ASYNC_UNSAFE）直接落库——既修复线上，又不破坏测试事务回滚。
# ====================================================================== #
_DB_FLUSH_QUEUE_SIZE = 50


class _DbFlushWorker:
    """把采样点批量落库搬到后台线程，保证发压的事件循环线程永不碰数据库。"""

    def __init__(self):
        self._queue = None
        self._thread = None
        self._lock = threading.Lock()
        self._disabled = False

    def _ensure_started(self):
        if self._thread is not None:
            return
        with self._lock:
            if self._thread is not None:
                return
            self._queue = queue.Queue(maxsize=_DB_FLUSH_QUEUE_SIZE)
            self._thread = threading.Thread(
                target=self._loop, name='perf-db-flush', daemon=True)
            self._thread.start()

    def submit(self, execution_id, batch):
        """交付一批已构建好的 PerfMetricSample 实例（独立列表，调用方不再持有）。"""
        if self._disabled or not batch:
            return
        self._ensure_started()
        try:
            self._queue.put_nowait((execution_id, batch))
        except queue.Full:
            try:
                self._queue.get_nowait()
                self._queue.task_done()
                self._queue.put_nowait((execution_id, batch))
            except (queue.Empty, queue.Full):
                pass

    def flush(self, timeout=5.0):
        """收尾时给终态落库一个有界的送达机会，超时即放弃。"""
        if self._queue is None:
            return
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._queue.unfinished_tasks == 0:
                return
            time.sleep(0.05)

    def _loop(self):
        while True:
            execution_id, batch = self._queue.get()
            try:
                if not self._disabled and batch:
                    from ..models import PerfExecution, PerfMetricSample
                    PerfMetricSample.objects.bulk_create(batch, batch_size=200)
                    PerfExecution.objects.filter(id=execution_id).update(
                        heartbeat_at=timezone.now())
            except Exception as exc:  # noqa: BLE001 - 数据库抖动不能中断压测
                logger.warning('采样点落库失败: %s', exc)
            finally:
                self._queue.task_done()


_db_flush_worker = _DbFlushWorker()


def _in_async_context():
    """与 django.utils.asyncio.async_unsafe 同款判据：当前线程是否有运行中事件循环。"""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def _async_db_allowed():
    """与 Django utils.asyncio.async_unsafe 同款放开开关（调用时读取，非冻结）。"""
    return bool(os.environ.get('DJANGO_ALLOW_ASYNC_UNSAFE'))


# ====================================================================== #
# 子进程侧：真正执行
# ====================================================================== #
def _db_sample_interval(planned_duration, sample_interval):
    """自适应入库粒度：长压测不能按秒落库，否则单次执行几万行采样点。"""
    if planned_duration <= 300:
        target = 1
    elif planned_duration <= 1800:
        target = 5
    else:
        target = 10
    return max(target, sample_interval)


def _set_unified_callback_state(execution, state, error=''):
    """Merge durable delivery state without replacing the trusted callback identity."""
    from ..models import PerfExecution

    with transaction.atomic():
        current = PerfExecution.objects.select_for_update().get(pk=execution.pk)
        script_ref = dict(current.script_ref or {})
        unified = dict(script_ref.get('unified_execution') or {})
        if not unified.get('job_id') or not unified.get('attempt_id'):
            return
        # A duplicate finalization must not turn acknowledged work into pending work.
        if state == 'pending' and unified.get('callback_state') in {'delivered', 'orphaned'}:
            return
        unified['callback_state'] = state
        if state == 'pending':
            unified['callback_attempted_at'] = timezone.now().isoformat()
        elif state == 'delivered':
            unified['callback_delivered_at'] = timezone.now().isoformat()
        if error:
            unified['callback_error'] = error
        else:
            unified.pop('callback_error', None)
        script_ref['unified_execution'] = unified
        current.script_ref = script_ref
        current.save(update_fields=['script_ref'])
        execution.script_ref = script_ref


def _mark_unified_callback_orphaned(execution, reason):
    _set_unified_callback_state(execution, 'orphaned', reason)


def _publish_unified_completion(execution):
    """Bridge a terminal performance execution back to a unified attempt."""
    unified = dict((execution.script_ref or {}).get('unified_execution') or {})
    job_id = unified.get('job_id')
    attempt_id = unified.get('attempt_id')
    if not job_id or not attempt_id or execution.status not in execution.FINAL_STATUSES:
        return False
    try:
        from apps.executions.models import ExecutionAttempt, ExecutionJob
        from apps.executions.result_events import ResultEventIngestor

        _set_unified_callback_state(execution, 'pending')
        job = ExecutionJob.objects.get(pk=job_id)
        attempt = ExecutionAttempt.objects.get(pk=attempt_id, job=job)
        if execution.status == 'STOPPED':
            target = 'cancelled'
            error_type = 'cancelled'
        elif execution.status == 'COMPLETED' and execution.sla_result != 'FAILED':
            target = 'passed'
            error_type = ''
        else:
            target = 'failed'
            error_type = 'assertion' if execution.sla_result == 'FAILED' else 'infrastructure'
        ResultEventIngestor.ingest(
            job,
            'run_finished',
            {
                'attempt': attempt.attempt_number,
                'status': target,
                'result': {
                    'performance_execution_id': execution.pk,
                    'execution_no': execution.execution_no,
                    'status': execution.status,
                    'summary': execution.summary or {},
                    'sla_result': execution.sla_result,
                    'verdict': execution.verdict,
                    'report_url': execution.report_url,
                },
                'error_type': error_type,
                'error_message': execution.error_message or '',
            },
            idempotency_key=f'performance:{execution.pk}:finished',
            worker_claim_id=unified.get('worker_claim_id') or None,
        )
        _set_unified_callback_state(execution, 'delivered')
    except ObjectDoesNotExist as exc:
        _mark_unified_callback_orphaned(execution, 'unified job or attempt no longer exists')
        logger.warning(
            'unified performance completion skipped for orphaned callback: execution=%s (%s)',
            execution.pk,
            exc.__class__.__name__,
        )
        return False
    except Exception:  # noqa: BLE001 - source completion must not break perf finalization
        logger.exception('unified performance completion callback failed: execution=%s', execution.pk)
        return False
    return True


def reconcile_unified_completions(limit=100):
    """Retry undelivered callbacks; unrelated manual runs never consume the batch."""
    from django.db.models import Q
    from ..models import PerfExecution

    candidates = PerfExecution.objects.filter(
        Q(script_ref__unified_execution__callback_state__isnull=True)
        | Q(script_ref__unified_execution__callback_state='pending'),
        status__in=PerfExecution.FINAL_STATUSES,
        script_ref__unified_execution__job_id__isnull=False,
        script_ref__unified_execution__attempt_id__isnull=False,
    ).order_by(
        'script_ref__unified_execution__callback_attempted_at', 'created_at', 'pk',
    )[:max(int(limit), 1)]
    attempted = 0
    for execution in candidates:
        if _publish_unified_completion(execution):
            attempted += 1
    return attempted


def run_execution(execution_id, stdout=None):
    """The child owns the unified lease for its entire process lifetime."""
    from ..models import PerfExecution
    from apps.executions.worker_leases import ExecutionClaimLost, ExecutionLeaseHeartbeat

    execution = PerfExecution.objects.get(pk=execution_id)
    unified = dict((execution.script_ref or {}).get('unified_execution') or {})
    claim_id = unified.get('worker_claim_id')
    if not claim_id:
        return _run_execution(execution_id, stdout=stdout)
    heartbeat = ExecutionLeaseHeartbeat(unified['job_id'], unified['attempt_id'], claim_id)
    try:
        with heartbeat:
            return _run_execution(execution_id, stdout=stdout, lease_heartbeat=heartbeat)
    except ExecutionClaimLost:
        execution.refresh_from_db()
        if execution.status not in PerfExecution.FINAL_STATUSES:
            _finalize_orphan(execution, 'STOPPED', 'Unified execution ownership was lost')
        return execution


def _run_execution(execution_id, stdout=None, lease_heartbeat=None):
    """子进程主逻辑。异常一律落到 FAILED，绝不留下 RUNNING 悬挂记录。"""
    from ..models import PerfExecution, PerfMetricSample, PerfRequestStat
    from apps.executions.worker_leases import ExecutionClaimLost

    def emit(msg):
        line = f'[{timezone.localtime():%H:%M:%S}] {msg}'
        if stdout:
            stdout.write(line)
        else:
            print(line, flush=True)

    _close_stale_connections()
    execution = PerfExecution.objects.select_related('scenario', 'project').get(id=execution_id)
    if (execution.status not in {'PENDING', 'PREPARING'}
            or execution.process_pid not in (None, os.getpid())):
        return execution
    scenario = execution.scenario

    art_dir = abs_artifact_dir(execution)
    os.makedirs(art_dir, exist_ok=True)
    raw_csv_path = os.path.join(art_dir, 'raw.csv.gz')

    if lease_heartbeat is not None:
        lease_heartbeat.raise_if_lost()
    preparing_heartbeat = timezone.now()
    if not _current_worker_queryset(
            execution, ['PENDING', 'PREPARING']).update(
                status='PREPARING', heartbeat_at=preparing_heartbeat):
        execution.refresh_from_db()
        return execution
    execution.status = 'PREPARING'
    execution.heartbeat_at = preparing_heartbeat
    push_update(execution.id, {'status': 'PREPARING', 'message': '正在准备压测环境'})

    snapshot = build_snapshot(scenario)
    # 严格使用执行创建时冻结的快照：即使快照为空也不回退到实时场景配置。
    # 否则场景在排队期间被清空/改动后，执行会悄悄按新配置跑，结果不可复现；
    # 空快照应当在引擎 prepare 阶段显式失败，而不是被掩盖。
    if execution.load_snapshot is not None:
        stored_load_snapshot = execution.load_snapshot
        snapshot['load_config'] = {
            key: value for key, value in stored_load_snapshot.items()
            if key != '_perf_observability'
        } if isinstance(stored_load_snapshot, dict) else stored_load_snapshot
    if execution.steps_snapshot is not None:
        snapshot['steps'] = execution.steps_snapshot
    # script_ref 决定引擎用「上传脚本」还是「场景生成」模式；JMETER 引擎在 prepare 阶段读取
    if execution.script_ref is not None:
        snapshot['script_ref'] = execution.script_ref

    sla_config = snapshot.get('sla_config') or {}
    sample_interval = max(int((snapshot.get('runtime_config') or {}).get('sample_interval') or 1), 1)
    planned = float((snapshot['load_config'] or {}).get('_planned_duration') or 0)
    db_interval = _db_sample_interval(planned, sample_interval)
    from .performance_window import persist_execution_observability
    persist_execution_observability(
        execution, snapshot.get('env_config'), snapshot.get('steps'), db_interval)

    state = {
        'engine': None,
        'pending': [],
        'last_db_offset': -db_interval,
        'aborted_by_sla': False,
        'cpu_warned': False,
        'peak_cpu': 0.0,
    }

    if lease_heartbeat is not None:
        lease_heartbeat.on_lost = lambda: state['engine'].stop() if state['engine'] else None

    from ..engines import get_engine_class
    from ..engines.base import EngineError
    from .sla import BreachDetector, evaluate

    detector = BreachDetector(sla_config, sample_interval=sample_interval)

    def on_log(level, message):
        emit(f'{level} {message}')

    def on_sample(sample):
        """采样回调：推 WS（每个点）+ 落库（按 db_interval 抽稀）+ SLA 熔断。"""
        if lease_heartbeat is not None and lease_heartbeat._lost.is_set():
            if state['engine']:
                state['engine'].stop()
            return
        offset = int(sample.get('ts_offset') or 0)
        cpu = float(sample.get('cpu_percent') or 0)
        state['peak_cpu'] = max(state['peak_cpu'], cpu)

        push_update(execution.id, {'status': 'RUNNING', 'sample': sample})

        if offset - state['last_db_offset'] >= db_interval:
            state['last_db_offset'] = offset
            state['pending'].append(PerfMetricSample(
                execution_id=execution.id,
                ts_offset=offset,
                active_users=int(sample.get('active_users') or 0),
                tps=float(sample.get('tps') or 0),
                avg_rt=float(sample.get('avg_rt') or 0),
                p90_rt=float(sample.get('p90_rt') or 0),
                p95_rt=float(sample.get('p95_rt') or 0),
                p99_rt=float(sample.get('p99_rt') or 0),
                error_rate=float(sample.get('error_rate') or 0),
                total_requests=int(sample.get('total_requests') or 0),
                cpu_percent=cpu,
                memory_mb=float(sample.get('memory_mb') or 0),
            ))

        # 批量落库 + 心跳，合并成一次数据库往返。
        # BUILTIN 引擎在 asyncio 事件循环线程里回调本函数，Django 禁止异步上下文
        # 同步访问数据库。门控与 Django 一致：仅当「异步上下文 且 未放开
        # ALLOW_ASYNC_UNSAFE」时交付给后台落库线程；其余直接落库（同步上下文本就
        # 安全；测试放开 ALLOW_ASYNC_UNSAFE 时落在事务内、可回滚）。
        if len(state['pending']) >= 10 or offset % 10 == 0:
            if _in_async_context() and not _async_db_allowed():
                batch = state['pending']
                state['pending'] = []
                _db_flush_worker.submit(execution.id, batch)
            else:
                _flush(state, execution)

        if cpu >= settings.PERF_LOAD_GEN_CPU_WARN and not state['cpu_warned']:
            state['cpu_warned'] = True
            emit(f'WARNING 压力机 CPU 达 {cpu}%，实测 TPS 可能已受压力机自身限制，'
                 f'报告数据可信度下降')

        if detector.check(sample) and not state['aborted_by_sla']:
            state['aborted_by_sla'] = True
            reason = detector.reason or 'SLA 指标持续超限'
            emit(f'ERROR SLA 持续超限，触发自动熔断：{reason}')
            push_update(execution.id, {'status': 'STOPPING', 'message': f'SLA 熔断：{reason}'})
            if state['engine']:
                state['engine'].stop()

    # ---- 信号处理：把 SIGTERM 转成引擎的优雅停止 ---- #
    def _on_term(signum, frame):  # noqa: ARG001
        emit('收到停止信号，正在优雅停止（等待在途请求收尾）')
        if state['engine']:
            state['engine'].stop()

    signal.signal(signal.SIGTERM, _on_term)
    signal.signal(signal.SIGINT, _on_term)

    result = None
    error_message = ''
    status = 'COMPLETED'
    lease_lost = False

    try:
        engine_class = get_engine_class(snapshot.get('engine') or 'BUILTIN')
        engine = engine_class(snapshot, on_sample=on_sample, on_log=on_log,
                              raw_csv_path=raw_csv_path)
        state['engine'] = engine

        if lease_heartbeat is not None:
            lease_heartbeat.raise_if_lost()
        engine.prepare()
        if lease_heartbeat is not None:
            lease_heartbeat.raise_if_lost()

        if lease_heartbeat is not None:
            lease_heartbeat.raise_if_lost()
        started_at = timezone.now()
        if not _current_worker_queryset(
                execution, ['PENDING', 'PREPARING']).update(
                    status='RUNNING', start_time=started_at, heartbeat_at=started_at):
            execution.refresh_from_db()
            if execution.status == 'STOPPING' and state['engine']:
                state['engine'].stop()
            return execution
        execution.status = 'RUNNING'
        execution.start_time = started_at
        execution.heartbeat_at = started_at
        push_update(execution.id, {'status': 'RUNNING', 'message': '压测开始',
                                   'start_time': execution.start_time.isoformat()})
        emit(f'压测开始：{scenario.name}（引擎 {snapshot.get("engine")}）')

        engine.run()
        if lease_heartbeat is not None:
            lease_heartbeat.raise_if_lost()
        result = engine.collect()
        if lease_heartbeat is not None:
            lease_heartbeat.raise_if_lost()

    except ExecutionClaimLost:
        lease_lost = True
        raise
    except EngineError as exc:
        if lease_heartbeat is not None:
            lease_heartbeat.raise_if_lost()
        status = 'FAILED'
        error_message = str(exc)
        emit(f'ERROR 配置校验失败：{exc}')
    except Exception as exc:  # noqa: BLE001 - 兜底，任何异常都要落终态
        if lease_heartbeat is not None:
            lease_heartbeat.raise_if_lost()
        status = 'FAILED'
        error_message = f'{type(exc).__name__}: {exc}'
        logger.exception('压测 %s 执行异常', execution.execution_no)
        emit(f'ERROR 执行异常：{error_message}')
    finally:
        _close_stale_connections()
        lost_error = None
        if lease_heartbeat is not None and not lease_lost:
            try:
                lease_heartbeat.raise_if_lost()
            except ExecutionClaimLost as exc:
                lease_lost = True
                lost_error = exc
        if not lease_lost:
            _flush(state, execution)
        # 排空已提交的采样批，确保进程退出前后台落库线程完成。
        _db_flush_worker.flush(timeout=5.0)
        if lost_error is not None:
            raise lost_error

    # ---- 收尾 ---- #
    execution.refresh_from_db(fields=['status'])
    if status != 'FAILED':
        if state['aborted_by_sla']:
            status = 'COMPLETED'  # 熔断是预期内的保护行为，结果由 SLA 判定体现
        elif execution.status == 'STOPPING':
            status = 'STOPPED'

    summary = (result or {}).get('summary') or {}
    if summary:
        summary['peak_load_gen_cpu'] = round(state['peak_cpu'], 1)
        summary['data_trustworthy'] = state['peak_cpu'] < settings.PERF_LOAD_GEN_CPU_WARN
        summary['stop_reason'] = (result or {}).get('stop_reason') or ''
        summary['aborted_by_sla'] = state['aborted_by_sla']
        summary['raw_rows'] = (result or {}).get('raw_rows') or 0

    sla_result, sla_detail = ('NOT_EVALUATED', [])
    if summary and sla_config.get('enabled'):
        sla_result, sla_detail = evaluate(sla_config, summary)

    stats = (result or {}).get('request_stats') or []
    if stats:
        if lease_heartbeat is not None:
            lease_heartbeat.raise_if_lost()
        PerfRequestStat.objects.bulk_create([
            PerfRequestStat(
                execution_id=execution.id,
                step_name=s.get('step_name', '')[:200],
                method=s.get('method', '')[:10],
                url=(s.get('url') or '')[:1000],
                total=s.get('total', 0),
                success=s.get('success', 0),
                failed=s.get('failed', 0),
                error_rate=s.get('error_rate', 0),
                tps=s.get('tps', 0),
                avg_rt=s.get('avg_rt', 0),
                min_rt=s.get('min_rt', 0),
                max_rt=s.get('max_rt', 0),
                p50_rt=s.get('p50_rt', 0),
                p90_rt=s.get('p90_rt', 0),
                p95_rt=s.get('p95_rt', 0),
                p99_rt=s.get('p99_rt', 0),
                sent_bytes=s.get('sent_bytes', 0),
                recv_bytes=s.get('recv_bytes', 0),
                error_detail=s.get('error_detail', []),
            ) for s in stats
        ], batch_size=200)

    execution.status = status
    execution.summary = summary
    execution.sla_result = sla_result
    execution.sla_detail = sla_detail

    # 验收目标评估（perf_targets）：基于场景的 perf_targets 字段，
    # 判定执行结果是否"通过"。与 SLA（实时熔断）不同，验收是事后判定。
    from .targets_eval import evaluate_targets
    perf_targets = getattr(scenario, 'perf_targets', None) or {}
    if perf_targets and stats:
        verdict, verdict_details = evaluate_targets(perf_targets, stats, summary)
        execution.verdict = verdict
        execution.verdict_details = verdict_details

    execution.error_message = (error_message or '')[:5000]
    execution.end_time = timezone.now()
    # 引擎上报的时长也统一 round，防御未来新引擎直接回传浮点噪声
    # （历史数据曾出现 300.8600000000000136 这类值导致前端显示异常）
    engine_duration = (result or {}).get('duration')
    execution.duration = round(engine_duration, 2) if engine_duration else (
        round((execution.end_time - execution.start_time).total_seconds(), 2)
        if execution.start_time else 0)
    execution.heartbeat_at = timezone.now()
    if lease_heartbeat is not None:
        lease_heartbeat.raise_if_lost()
    saved = _current_worker_queryset(execution, PerfExecution.ACTIVE_STATUSES).update(
        status=status,
        summary=summary,
        sla_result=sla_result,
        sla_detail=sla_detail,
        verdict=execution.verdict,
        verdict_details=execution.verdict_details,
        error_message=execution.error_message,
        end_time=execution.end_time,
        duration=execution.duration,
        heartbeat_at=execution.heartbeat_at,
    )
    if not saved:
        execution.refresh_from_db()
        return execution

    # 紧跟终态回写任务计数：报告生成可能耗时数秒，放在其后会让
    # 「执行已结束但任务统计还是旧值」的窗口肉眼可见
    _update_task_stats(execution)
    _publish_unified_completion(execution)

    # 报告生成失败不应改变执行结论
    try:
        from .reporter import generate_report
        report_path = generate_report(execution)
        if report_path:
            execution.report_url = report_path
            execution.save(update_fields=['report_url'])
    except Exception as exc:  # noqa: BLE001
        logger.warning('压测 %s 报告生成失败: %s', execution.execution_no, exc)
        emit(f'WARNING 报告生成失败：{exc}')

    push_update(execution.id, {
        'status': status,
        'message': '压测结束',
        'summary': summary,
        'sla_result': sla_result,
        'finished': True,
    })
    emit(f'压测结束：{status}，共 {summary.get("total_requests", 0)} 次请求，'
         f'TPS {summary.get("tps", 0)}，错误率 {summary.get("error_rate", 0)}%，SLA {sla_result}')

    # 终态推送值得等一小会儿，但必须有界，否则进程退不掉
    flush_push_updates(timeout=3.0)

    _notify_if_needed(execution)
    return execution


def _flush(state, execution):
    """批量写采样点 + 更新心跳。

    注意：run_execution 内的模型导入是局部的，本模块级函数必须在自身作用域导入，
    否则会因 NameError 被上方 except 吞掉，导致采样点与心跳从未真正落库
    （历史缺陷：时序曲线全空 + 长压测被僵尸回收误判）。
    """
    from ..models import PerfExecution, PerfMetricSample

    pending = state.get('pending') or []
    try:
        if pending:
            PerfMetricSample.objects.bulk_create(pending, batch_size=200)
            state['pending'] = []
        PerfExecution.objects.filter(id=execution.id).update(heartbeat_at=timezone.now())
    except Exception as exc:  # noqa: BLE001 - 数据库抖动不能中断压测
        logger.warning('采样点落库失败: %s', exc)
        state['pending'] = []


def _resolve_task(execution):
    """定位拉起本次执行的定时任务。

    优先用外键；老数据（外键为空）才退回按场景反查，此时同场景多任务只能取其一。
    """
    if execution.scheduled_task_id:
        return execution.scheduled_task
    if execution.trigger_type != 'SCHEDULED':
        return None
    return execution.scenario.scheduled_tasks.filter(status__in=['ACTIVE', 'PAUSED']).first()


def _update_task_stats(execution):
    """把压测结果回写到定时任务的成败计数。

    调度器只负责「拉起」，真正的成败要等压测跑完才知道，因此计数在这里落。
    判定口径：执行完成且 SLA 未失败才算成功。
    """
    task = _resolve_task(execution)
    if task is None:
        return
    success = execution.status == 'COMPLETED' and execution.sla_result != 'FAILED'
    if success:
        error = ''
    elif execution.error_message:
        error = execution.error_message
    else:
        error = f'执行 {execution.execution_no} 状态 {execution.status}，SLA {execution.sla_result}'
    try:
        task.refresh_from_db()
        if success:
            task.success_count += 1
        else:
            task.fail_count += 1
        task.last_error = error[:2000]
        task.save(update_fields=['success_count', 'fail_count', 'last_error', 'updated_at'])
    except Exception as exc:  # noqa: BLE001 - 统计回写失败不应影响执行结果
        logger.warning('定时压测任务统计回写失败: %s', exc)


def _notify_if_needed(execution):
    """定时任务触发的执行按配置发通知。手动执行不打扰。"""
    if execution.trigger_type != 'SCHEDULED':
        return
    task = _resolve_task(execution)
    if not task or task.notify_on == 'NEVER' or not task.notify_channels:
        return
    if task.notify_on == 'ON_SLA_FAIL' and execution.sla_result != 'FAILED':
        return
    try:
        from .notifier import send_execution_notification
        send_execution_notification(
            execution, task.notify_channels,
            owner_id=task.notify_channels_set_by_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning('压测通知发送失败: %s', exc)
