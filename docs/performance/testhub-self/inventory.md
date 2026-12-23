# TestHub 自身接口清单

完整的1077项方法、路径、鉴权、来源与执行边界见 [inventory.json](inventory.json)。当前 HTTP 声明枚举可追溯，整体覆盖仍为 partial；8 个接口操作有本轮单一隔离 fixture 的运行时断言。WebSocket、关闭开关及插件不在该枚举内。

| 类别 | 数量 |
|---|---:|
| admin | 7 |
| callback | 1 |
| core-business | 411 |
| high-risk-write | 629 |
| supporting | 29 |

[方案](plan.md)、[负载模型](load-model.json) 和 [低负载实测](results-smoke.md) 说明被选场景。未选择写入、管理和回调操作不获执行授权。
