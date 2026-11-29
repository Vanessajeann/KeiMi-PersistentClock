# KeiMi 2.7.0 常驻功耗/温度刷新适配审计

## 结论

对用户提供的 `KeiMi-v2.7.0+0b24ce7f-release.apk`（SHA-256：`a6bcc699250a796e763bd67d02ec57259e475b15cb9a5dc6a326eb5166a44712`）进行了 DEX 静态检查。该版本已经包含状态栏时钟和功耗/温度常驻刷新链路，故本次不向 APK 注入旧版第二套 Hook，也不伪造二次修改版 APK。

## 已确认的内部路径

- `Lb15.run()`：注册 `android.intent.action.BATTERY_CHANGED`，解析电池快照并投递给后台 Handler。
- `Le15.o1()`：创建并启动 `KeiMi-StatusClockBattery` 专用 HandlerThread。
- `Ld15.intercept()`：拦截时钟 TextView 更新，触发 `Le15.I(TextView,long)`，并通过 `Handler.postAtTime` 安排下一次刷新。
- `Le15.ol(long)`：按配置计算下一次调度时间。
- `Lc15.I()`：清理旧回调并触发下一轮刷新。
- `Le15.l(...)` 与 `Lz05.o(...)`：合成时钟、功率（W）及温度（°C）文本。
- `Le15.I1(...)` / `Le15.I0(...)`：管理时钟视图注册、解绑。
- `Le15.oI()`：清理 Handler 回调并安全退出工作线程。

DEX 中存在配置项：`status_bar_clock_metrics_enabled`、`status_bar_clock_show_power`、`status_bar_clock_show_temperature`、`status_bar_clock_refresh_seconds`、`status_bar_clock_show_seconds`、`status_bar_clock_hide_units`。

## 旧补丁兼容性

原补丁面向 2.5.0 的 `xg4/ep4/ug4` 结构。2.7.0 采用独立状态栏时钟管理器；重复注入 `TextView.setText` Hook 可能造成重复回调、递归写入或状态栏异常。仓库的旧版脚本现增加了 2.7.x 结构检测，避免误用。

## 使用建议

打开指标总开关，分别开启功耗和温度显示。刷新间隔可选 1/2/3 秒：追求更及时显示用 1 秒；想平衡响应和调度频率可先用 2 秒。秒钟、隐藏单位按显示偏好设置。

若显示仍未刷新，先检查 LSPosed 是否启用 KeiMi、SystemUI 是否在作用域内，以及指标/功耗/温度开关是否开启，不要叠加旧 Hook。

## 验证边界

本次 DEX 静态检查 7 项通过。未执行 Apktool 重新编译、apksigner 验签、安装或真机实测；因此不宣称手机测试通过。建议实机检查跨分钟、息屏/亮屏、充电插拔、控制中心展开/收起和不同刷新间隔。
