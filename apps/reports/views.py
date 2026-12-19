import csv
from datetime import timedelta, datetime
from io import StringIO

from rest_framework import viewsets, permissions
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied, ValidationError
from apps.projects.access import user_can_write_project
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_view
from django.db.models import Count, Sum, F, Avg, Q, IntegerField, Func
from django.db.utils import NotSupportedError
from django.db.models.functions import TruncDate, Length
from django.http import HttpResponse
from django.utils import timezone
from .models import TestReport, ReportTemplate
from .serializers import TestReportSerializer, accessible_report_projects
from apps.executions.models import TestPlan, TestRun, TestRunCase
from apps.projects.models import Project
from apps.testcases.models import TestCase
from apps.requirement_analysis.models import RequirementAnalysis, GeneratedTestCase, BusinessRequirement


def get_accessible_projects(user):
    return accessible_report_projects(user)


def report_window(request):
    """Use the same inclusive local-day range for panels and CSV export."""
    raw = str(request.query_params.get('days', '7'))
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 3 or not 1 <= int(raw) <= 366:
        raise ValidationError({'days': 'must be an integer from 1 to 366'})
    days = int(raw)
    end_date = timezone.localdate() + timedelta(days=1)
    current_tz = timezone.get_current_timezone()
    begin = timezone.make_aware(datetime.combine(end_date - timedelta(days=days), datetime.min.time()), current_tz)
    end = timezone.make_aware(datetime.combine(end_date, datetime.min.time()), current_tz)
    return days, begin, end


def report_cases(request, begin, end):
    queryset = TestRunCase.objects.filter(
        test_run__project__in=get_accessible_projects(request.user),
        executed_at__gte=begin, executed_at__lt=end,
        status__in=['passed', 'failed', 'blocked', 'retest'],
    )
    if request.query_params.get('project'):
        queryset = queryset.filter(test_run__project_id=request.query_params['project'])
    if request.query_params.get('version'):
        queryset = queryset.filter(test_run__version_id=request.query_params['version'])
    return queryset


class JsonArrayLength(Func):
    output_field = IntegerField()
    arity = 1

    def as_sql(self, compiler, connection, **extra_context):
        value_sql, params = compiler.compile(self.source_expressions[0])
        if connection.vendor == 'sqlite':
            return (
                f"CASE WHEN JSON_TYPE({value_sql}) = 'array' "
                f'THEN JSON_ARRAY_LENGTH({value_sql}) ELSE 0 END',
                [*params, *params],
            )
        if connection.vendor == 'mysql':
            return (
                f"CASE WHEN JSON_TYPE({value_sql}) = 'ARRAY' "
                f'THEN JSON_LENGTH({value_sql}) ELSE 0 END',
                [*params, *params],
            )
        raise NotSupportedError('JSON array length is supported only on SQLite and MySQL')


@extend_schema_view(
    list=extend_schema(operation_id='test_reports_list', responses=OpenApiTypes.OBJECT),
    retrieve=extend_schema(operation_id='test_reports_retrieve', responses=OpenApiTypes.OBJECT),
    create=extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT),
    update=extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT),
    partial_update=extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT),
    destroy=extend_schema(responses=OpenApiTypes.OBJECT),
)
class TestReportViewSet(viewsets.ModelViewSet):
    """测试报告视图集"""
    queryset = TestReport.objects.all()
    serializer_class = TestReportSerializer
    permission_classes = [permissions.IsAuthenticated]

    def perform_create(self, serializer):
        serializer.save(generated_by=self.request.user)

    def perform_destroy(self, instance):
        if not user_can_write_project(self.request.user, instance.project):
            raise PermissionDenied('没有权限管理该项目的报告')
        instance.delete()

    def get_queryset(self):
        return self.queryset.filter(
            project__in=get_accessible_projects(self.request.user)
        ).distinct()
    
    @action(detail=False, methods=['get'])
    def dashboard(self, request):
        """Lifetime inventory plus explicitly period-scoped execution KPIs."""
        _, begin, end = report_window(request)
        project_id = request.query_params.get('project')
        
        # 基础查询集
        plans_qs = TestPlan.objects.filter(
            is_active=True,
            projects__in=get_accessible_projects(request.user),
        ).distinct()
        cases_qs = TestCase.objects.filter(
            project__in=get_accessible_projects(request.user),
        )
        
        if project_id:
            plans_qs = plans_qs.filter(projects__id=project_id)
            cases_qs = cases_qs.filter(project_id=project_id)
            
        # 统计数据
        total_plans = plans_qs.count()
        total_cases = cases_qs.count()
        
        # One grouped query supplies progress for every visible run, rather
        # than five or six count queries for each run in every plan.
        runs_qs = TestRun.objects.filter(
            test_plan__in=plans_qs,
            project__in=get_accessible_projects(request.user),
        )
        if project_id:
            runs_qs = runs_qs.filter(project_id=project_id)
        annotated_runs = runs_qs.annotate(
            case_total=Count('run_cases'),
            case_tested=Count('run_cases', filter=Q(run_cases__status__in=['passed', 'failed', 'blocked', 'retest'])),
            case_passed=Count('run_cases', filter=Q(run_cases__status='passed')),
        )
        plan_progresses = {}
        for run in annotated_runs.values('test_plan_id', 'case_total', 'case_tested').iterator():
            progress = round(100 * run['case_tested'] / run['case_total'], 1) if run['case_total'] else 0
            aggregate = plan_progresses.setdefault(run['test_plan_id'], [0, 0])
            aggregate[0] += progress
            aggregate[1] += 1
        avg_plan_progress = round(
            sum(total / count for total, count in plan_progresses.values()) / len(plan_progresses), 1,
        ) if plan_progresses else 0

        period = report_cases(request, begin, end).aggregate(
            tested=Count('pk'),
            passed=Count('pk', filter=Q(status='passed')),
            defects=Sum(JsonArrayLength('defects'), default=0),
        )
        pass_rate = round(100 * period['passed'] / period['tested'], 1) if period['tested'] else 0
        defects_count = period['defects']
        
        return Response({
            'active_plans': total_plans,
            'plan_progress': avg_plan_progress,
            'total_cases': total_cases,
            'total_defects': defects_count,
            'pass_rate': pass_rate
        })

    @action(detail=False, methods=['get'])
    def status_distribution(self, request):
        """获取所选时间范围内的执行状态分布。"""
        _, begin, end = report_window(request)
        distribution = report_cases(request, begin, end).values('status').annotate(count=Count('id'))
        
        result = {item['status']: item['count'] for item in distribution}
        for status, _ in TestRunCase.STATUS_CHOICES:
            if status not in result:
                result[status] = 0
                
        return Response(result)

    @action(detail=False, methods=['get'])
    def defect_distribution(self, request):
        """获取所选时间范围内的失败优先级分布。"""
        _, begin, end = report_window(request)
        qs = report_cases(request, begin, end).filter(status='failed')
        distribution = qs.values('priority').annotate(count=Count('id'))
        
        # 映射优先级显示
        priority_map = dict(TestRunCase.PRIORITY_CHOICES)
        result = []
        for item in distribution:
            result.append({
                'name': priority_map.get(item['priority'], item['priority']),
                'value': item['count']
            })
            
        return Response(result)

    @action(detail=False, methods=['get'])
    def failed_cases_top(self, request):
        """获取所选时间范围内的失败用例TOP榜。"""
        _, begin, end = report_window(request)
        qs = report_cases(request, begin, end).filter(status='failed')
        # 按 testcase 分组统计失败次数
        top_failed = qs.values(
            'testcase__id', 'testcase__title'
        ).annotate(
            fail_count=Count('id')
        ).order_by('-fail_count')[:10]
        
        return Response(top_failed)

    @action(detail=False, methods=['get'])
    def execution_trend(self, request):
        """获取所选时间范围内的每日执行趋势。"""
        days, begin, end = report_window(request)
        current_tz = timezone.get_current_timezone()
        start_date = timezone.localdate(begin)
        qs = report_cases(request, begin, end)
        daily_counts = list(qs.order_by().annotate(
            day=TruncDate('executed_at', tzinfo=current_tz),
        ).values('day').annotate(count=Count('pk')))
        date_map = {row['day'].isoformat(): row['count'] for row in daily_counts if row['day'] is not None}
        if any(row['day'] is None for row in daily_counts):
            # MySQL installations without timezone tables cannot use CONVERT_TZ.
            # Count bounded UTC windows in one SQL aggregate instead of loading
            # every timestamp into Python or issuing a query per day.
            windows = {}
            for offset in range(days):
                day = start_date + timedelta(days=offset)
                begin = timezone.make_aware(datetime.combine(day, datetime.min.time()), current_tz)
                end = timezone.make_aware(datetime.combine(day + timedelta(days=1), datetime.min.time()), current_tz)
                windows[f'd{offset}'] = Count('pk', filter=Q(executed_at__gte=begin, executed_at__lt=end))
            counts = qs.aggregate(**windows)
            date_map = {
                (start_date + timedelta(days=offset)).isoformat(): counts[f'd{offset}']
                for offset in range(days)
            }
        
        # 补全日期
        result = []
        for i in range(days):
            date = start_date + timedelta(days=i)
            date_str = date.strftime('%Y-%m-%d')
            result.append({
                'date': date_str,
                'count': date_map.get(date_str, 0)
            })
            
        return Response(result)

    @action(detail=False, methods=['get'])
    def ai_efficiency(self, request):
        """AI/cohort metrics use records created in the selected period."""
        _, begin, end = report_window(request)
        project_id = request.query_params.get('project')
        
        cases_qs = TestCase.objects.filter(
            project__in=get_accessible_projects(request.user), created_at__gte=begin, created_at__lt=end,
        )
        generated_qs = GeneratedTestCase.objects.filter(
            requirement__analysis__document__project__in=get_accessible_projects(request.user),
            created_at__gte=begin, created_at__lt=end,
        )
        requirements_qs = BusinessRequirement.objects.filter(
            analysis__document__project__in=get_accessible_projects(request.user),
            created_at__gte=begin, created_at__lt=end,
        )
        
        if project_id:
            cases_qs = cases_qs.filter(project_id=project_id)
            generated_qs = generated_qs.filter(requirement__analysis__document__project_id=project_id)
            requirements_qs = requirements_qs.filter(analysis__document__project_id=project_id)
            
        # 1. AI生成 vs 人工创建
        ai_count = generated_qs.count()
        adopted_ai_count = generated_qs.filter(status='adopted').count()
        total_cases = cases_qs.count()
        manual_count = max(0, total_cases - adopted_ai_count)
        
        # 2. 生成采纳率
        adoption_rate = round((adopted_ai_count / ai_count * 100), 1) if ai_count > 0 else 0
        
        # 3. 需求覆盖率
        total_reqs = requirements_qs.count()
        covered_reqs = generated_qs.filter(status='adopted').values('requirement').distinct().count()
        coverage_rate = round((covered_reqs / total_reqs * 100), 1) if total_reqs > 0 else 0
        
        # 4. 节省时间估算
        saved_hours = round(ai_count * 15 / 60, 1)
        
        return Response({
            'ai_vs_manual': {
                'ai': ai_count,
                'manual': manual_count
            },
            'adoption_rate': adoption_rate,
            'requirement_coverage': coverage_rate,
            'saved_hours': saved_hours
        })

    @action(detail=False, methods=['get'])
    def export(self, request):
        """Export a bounded, project-scoped report as a downloadable CSV."""
        days, start_at, end_at = report_window(request)

        projects = get_accessible_projects(request.user)
        project_id = request.query_params.get('project')
        project_name = 'All accessible projects'
        if project_id not in (None, ''):
            if not str(project_id).isascii() or not str(project_id).isdecimal() or len(str(project_id)) > 19:
                return Response({'project': 'must be a valid project ID'}, status=400)
            if not 1 <= int(project_id) <= 2**63 - 1:
                return Response({'project': 'must be a valid project ID'}, status=400)
            project = projects.filter(pk=int(project_id)).first()
            if project is None:
                return Response({'detail': 'Project does not exist or is not accessible'}, status=404)
            projects = projects.filter(pk=project.pk)
            project_name = project.name

        start_date = timezone.localdate(start_at)
        current_tz = timezone.get_current_timezone()
        executed_cases = TestRunCase.objects.filter(
            test_run__project__in=projects,
            executed_at__gte=start_at,
            executed_at__lt=end_at,
            status__in=['passed', 'failed', 'blocked', 'retest'],
        )

        output = StringIO(newline='')
        writer = csv.writer(output)

        def write_row(*values):
            safe_values = []
            for value in values:
                if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
                    value = "'" + value
                safe_values.append(value)
            writer.writerow(safe_values)

        write_row('section', 'metric', 'value')
        write_row('filter', 'project_id', project_id or '')
        write_row('filter', 'project_name', project_name)
        write_row('filter', 'days', days)
        write_row('summary', 'active_plans', TestPlan.objects.filter(
            is_active=True, projects__in=projects,
        ).distinct().count())
        write_row('summary', 'total_cases', TestCase.objects.filter(project__in=projects).count())

        statuses = dict(executed_cases.order_by().values('status').annotate(total=Count('pk')).values_list('status', 'total'))
        for status_value, _label in TestRunCase.STATUS_CHOICES:
            write_row('status', status_value, statuses.get(status_value, 0))
        total_evaluated = sum(statuses.get(value, 0) for value in ('passed', 'failed', 'blocked', 'retest'))
        pass_rate = round(statuses.get('passed', 0) * 100 / total_evaluated, 1) if total_evaluated else 0
        write_row('summary', 'pass_rate_percent', pass_rate)
        defects_count = executed_cases.aggregate(total=Sum(JsonArrayLength('defects'), default=0))['total'] or 0
        write_row('summary', 'defect_references', defects_count)

        daily_rows = list(executed_cases.order_by().annotate(
            day=TruncDate('executed_at', tzinfo=current_tz),
        ).values('day').annotate(total=Count('pk')))
        daily_counts = {row['day'].isoformat(): row['total'] for row in daily_rows if row['day'] is not None}
        if any(row['day'] is None for row in daily_rows):
            windows = {}
            for offset in range(days):
                day = start_date + timedelta(days=offset)
                day_start = timezone.make_aware(datetime.combine(day, datetime.min.time()), current_tz)
                day_end = timezone.make_aware(datetime.combine(day + timedelta(days=1), datetime.min.time()), current_tz)
                windows[f'd{offset}'] = Count('pk', filter=Q(executed_at__gte=day_start, executed_at__lt=day_end))
            counts = executed_cases.aggregate(**windows)
            daily_counts = {
                (start_date + timedelta(days=offset)).isoformat(): counts[f'd{offset}']
                for offset in range(days)
            }
        for offset in range(days):
            day = start_date + timedelta(days=offset)
            write_row('trend', day.isoformat(), daily_counts.get(day.isoformat(), 0))

        failed = executed_cases.filter(status='failed').order_by().values(
            'testcase__title',
        ).annotate(fail_count=Count('pk')).order_by('-fail_count', 'testcase__title')[:10]
        for row in failed:
            write_row('failed_case', str(row['testcase__title'] or ''), row['fail_count'])

        filename = f"testhub-report-{timezone.localdate():%Y%m%d}.csv"
        response = HttpResponse('\ufeff' + output.getvalue(), content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response

    @action(detail=False, methods=['get'])
    def team_workload(self, request):
        """获取所选时间范围内的团队工作量。"""
        _, begin, end = report_window(request)
        qs = report_cases(request, begin, end).filter(executed_by__isnull=False)
        # 统计执行数量
        execution_stats = qs.values(
            'executed_by__username'
        ).annotate(
            count=Count('id')
        ).order_by('-count')[:10]
        
        # 统计发现缺陷数量
        defect_stats = {}
        defect_qs = qs.filter(status__in=['failed', 'blocked'])
        defect_data = defect_qs.values('executed_by__username').annotate(count=Count('id'))
        for item in defect_data:
            defect_stats[item['executed_by__username']] = item['count']
            
        result = []
        for item in execution_stats:
            username = item['executed_by__username']
            result.append({
                'username': username,
                'execution_count': item['count'],
                'defect_count': defect_stats.get(username, 0)
            })
            
        return Response(result)