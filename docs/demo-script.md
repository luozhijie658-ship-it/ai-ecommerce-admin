# 白瓷马克杯的一笔取消单｜180 秒面试演示

> 一笔已付款订单取消后，库存、销售额和操作责任能否同时对上？

七段共 **180 秒**。使用独立 PostgreSQL 演示库，选品、比价、上架、影刀执行与客服模型用 `mock`。下文金额与数量是指定样本的**预期值**。最后由管理员在「审计日志」查出取消记录并导出 CSV。

**验收依据**　模块 0～10 已全部交付，[静态资源 P1 已关闭](progress.md#静态资源双路径复验)。`50f9706` 验收的 [679 项 pytest](progress.md#模块-10-后端实测) 与 [106 项 Playwright](progress.md#模块-10-前端实测) 共 **785 项自动化测试全部通过**。

## 场前准备

1. 按 [Docker 启动说明](../README.md#docker-快速启动) 准备可复位的演示环境。确认 API 和 worker 健康，初始没有订单或问答。两个浏览器配置文件分别登录管理员和运营，使用虚构身份。把下单和取消安排在同一 UTC 日。
2. 管理员在「自动选品」新建模拟任务，类目填「杯具」，抓取上限设为 2。运营点「手动执行」，待执行完成，从候选列表点「导入商品库」。[两条样本](../backend/app/providers.py)去重后只导入一件白瓷马克杯。
3. 管理员从商品详情的「自动比价 → 比价目标」添加淘宝 `tb-cup-1`，回「价格快照」**仅点一次「刷新比价」**。首轮为 24.90 元，第二轮会变成 12.45 元。保留首轮预警画面。管理员驳回，理由填「售价高于竞品，请核实同款报价。」运营在「商品库管理 → 已驳回」将售价从 29.90 改到 26.90 元，点「暂存修改 → 提交重审」。确认待审、版本 4、库存 0。[操作参考](../frontend/tests/reviews.spec.ts)
4. 管理员在「知识库管理」建一条政策，标题填「发货时间」，正文用下方[示例政策](api.md#知识库管理示例)。不录入退货政策。另在「影刀 RPA → 创建任务」预先完成一次模拟报表导出，保留执行日志。报表来自[固定样本](../backend/app/rpa_reports.py)，现场金额以经营看板为准。
5. 预开选品执行、审核、自动上架、影刀日志、库存、订单、看板、客服标签页。管理员打开[审计日志](http://127.0.0.1:8000/audit-logs)，动作选「取消订单 · order.cancel」，填入运营演示邮箱，起止日期均设为 UTC 当日，留到第 7 段再点「查询」。准备好两句提问及备用的[审计演示命令](#审计演示命令)。用同版本隔离环境预录易受延迟影响的片段，隐藏凭据、原始请求头、真实邮箱和 IP。排练后复位演示库，保留预置状态。

**政策正文**

> 普通订单付款后 48 小时内发货。预售商品按商品页标注的日期发货。

**现场提问**

1. 这件商品的售价和可售库存是多少？普通订单发货时间？
2. 拆封后能无条件退货吗？

## 七段分镜

### 01　00:00–00:15　提出对账问题（15 秒）

- **操作与画面**　打开 [README 架构图](../README.md#业务闭环与架构)，沿「人工审核 → 自动上架 → 订单 → 取消退回」指一遍，切到运营界面。
- **讲稿**　「一笔已付款订单取消后，库存、销售额和操作责任能否同时对上？今天只用一只杯子。上游用模拟服务，订单和库存都写进 PostgreSQL。」
- **备用**　若 Mermaid 未渲染，展示 README 首屏对账表，指向付款和取消两行。

### 02　00:15–00:40　从重复商品到人工放行（25 秒）

- **操作与画面**　展示选品的 2 条抓取、1 条新增、1 条重复。切管理员的「人工审核 → 审核」，打开审核历史，核对驳回原因、竞品价与当前售价，点「审核通过」。
- **讲稿**　「两个平台报的是同一款杯子，候选只保留一件。对照 24.90 元的报价，原价高了 20.08%，触发 10% 预警。运营调到 26.90 元后，价差缩小到 8.03%。管理员核对这一版后才放行。」
- **备用**　遇到版本冲突，点「刷新队列」复核最新版本。若误刷第二轮报价，展示已标注的首轮回放，切到预置的审核通过状态。

### 03　00:40–01:05　等待平台确认（25 秒）

- **操作与画面**　运营打开「自动上架 → 发起上架」，搜索并勾选白瓷马克杯，点「自动上架（1）」，选择京东并确认。等待时切至影刀模拟报表的「执行日志」，再回上架任务核对成功与商品已上架。
- **讲稿**　「提交只代表进了队列。平台确认成功才改上架状态，结果不确定时先查单。旁边是独立的影刀队列，可以核对派发和回执。真实客户端要通过签名、时间窗和一次性随机数校验。」
- **备用**　任务长时间排队时，说明正在等待 worker，播放标注为「同版本回放」的成功片段，切到对应已上架快照继续。不要重复提交。

### 04　01:05–01:35　入库、下单、确认付款（30 秒）

- **操作与画面**　运营在「库存管理」为杯子入库 7 件。在「订单管理 → 创建订单」选择手动来源，搜索商品，数量填 2，提交。详情核对「下单扣减 7 → 5」，点「确认付款」，保留订单详情标签页，刷新首页。
- **讲稿**　「库里有七件，下单两件就剩五件。扣减时数据库检查余额，多种商品中有一项不足，整单都会回滚。付款后看板计一笔订单，金额是 26.90 乘两件，正好 53.80 元。」
- **备用**　若看板未更新，先核对订单已付款，再刷新或查看 `GET /api/v1/dashboard/summary` 的 `as_of` 与 `effective_gmv`。不要点「确认发货」，已发货订单不能取消。

### 05　01:35–02:05　客服给出依据，也知道何时停下（30 秒）

- **操作与画面**　运营打开「AI 智能客服」，新建会话并选定白瓷马克杯。粘贴第一问，展开商品和政策两条引用。再发第二问，展示建议转人工和空引用。
- **讲稿**　「售价 26.90、库存五件，来自刚才的商品记录。普通订单付款后 48 小时内发货，依据是这段政策。拆封退货没有依据，所以建议转人工。历史固定题 86 项符合预期，其中 54 项就应该转人工。」
- **备用**　服务异常时展示[同类回归用例](../frontend/tests/support.spec.ts)和脱敏回放。明确[历史 86 项](progress.md#收官基线)限于模拟环境的固定样本，仓库当前有 31 项可独立回放。

### 06　02:05–02:30　取消后核对库存和销售额（25 秒）

- **操作与画面**　回到同一订单，点「取消订单 → 确认取消」。查看「取消退回 5 → 7」和退库对账提示。刷新看板，指向订单总数、有效 GMV 和当天趋势。
- **讲稿**　「取消后两件全部退回，库存恢复到七。订单记录仍在，订单数还是一，但它已经退出有效销售额，53.80 元归零。重复取消也只会返回同一笔退库结果。」
- **备用**　若网络中断，先重读原订单详情，核对状态和流水。若跨 UTC 日，按订单创建日定位趋势点，结合全库汇总解释。

### 07　02:30–03:00　用同一订单追到操作人（30 秒）

- **操作与画面**　展示运营侧栏没有「审计日志」，切到管理员预填的审计页，点「查询 → 详情」。核对操作者、时间、`paid → canceled` 和退回数量 2。复制资源 ID（订单 UUID），关闭详情，点「导出 CSV」下载这 1 条记录。点「重置」，把订单 UUID 粘到「关键词」并查询，按时间倒序展示取消、付款、创建三条事件。
- **讲稿**　「运营能取消订单，只有管理员能查全站日志。这里能看到谁在何时取消了哪笔订单，状态从已付款变为已取消，涉及两件。按订单 ID 查到三步，按商品 ID 还能核对扣减和退回。数量、金额和责任都能核对。」
- **备用**　若筛选为空，先检查 UTC 日期和操作者，勿把订单号当作内部 UUID。页面操作受阻时运行 `Show-DemoCancellation`，核对运营查列表和导出均为 403、管理员导出 1 条匹配记录。接口临时不可用时展示同版本、已脱敏的回放，说明未能现场完成导出。

## 审计演示命令

仅用于本机隔离环境的备用演示。在 **PowerShell 7** 中先粘贴下面的代码，按提示输入两组演示账号。登录在投屏前完成，不把口令写进命令。命令只显示所需字段，CSV 保存到当前用户的临时目录。

```powershell
$demoApi = 'http://127.0.0.1:8000/api/v1'
function New-DemoLogin([string]$role) {
    $cred = Get-Credential -Message "请输入虚构的$role 演示账号"
    $form = @{ username = $cred.UserName; password = $cred.GetNetworkCredential().Password }
    $auth = Invoke-RestMethod "$demoApi/login/access-token" -Method Post -Body $form -ErrorAction Stop
    return @{ Authorization = "Bearer $($auth.access_token)" }
}
$adminHeaders = New-DemoLogin '管理员'
$opsHeaders = New-DemoLogin '运营'
$ops = Invoke-RestMethod "$demoApi/users/me" -Headers $opsHeaders

function Show-DemoCancellation {
    $ErrorActionPreference = 'Stop'
    $base = "$demoApi/audit-logs"
    foreach ($url in @($base, "$base/export")) {
        $deny = Invoke-WebRequest $url -Headers $opsHeaders -SkipHttpErrorCheck
        if ($deny.StatusCode -ne 403) { throw '运营权限与预期不一致，请检查演示账号' }
        "运营 $url  →  $($deny.StatusCode)"
    }
    $day = [datetime]::UtcNow.ToString('yyyy-MM-dd')
    $email = [uri]::EscapeDataString($ops.email)
    $query = "action=order.cancel&actor_email=$email&start_date=$day&end_date=$day"
    $log = Invoke-RestMethod "${base}?$query" -Headers $adminHeaders
    if ($log.count -ne 1) { throw '预期当天该运营仅取消一单，请核对筛选条件' }
    $entry = $log.data[0]
    $entry | Format-List actor_email, created_at, resource_id, summary, detail_json
    $csv = Join-Path ([IO.Path]::GetTempPath()) "demo-$([guid]::NewGuid()).csv"
    Invoke-WebRequest "$base/export?$query" -Headers $adminHeaders -OutFile $csv
    $rows = @(Import-Csv $csv)
    if ($rows.Count -ne 1 -or $rows[0].id -ne $entry.id) { throw 'CSV 核对失败' }
    "CSV 已核对 $($rows.Count) 条，文件 $csv"
    $history = Invoke-RestMethod "${base}?keyword=$($entry.resource_id)" -Headers $adminHeaders
    $history.data | Sort-Object created_at | Format-Table action, summary, created_at
}
# 第 7 段需要改用接口演示时执行 Show-DemoCancellation
```

**收场**　确认三条订单事件外，还有两条以商品为主对象的库存事件，可通过详情里的 `order_id` 关联。导出记录表示服务端生成文件，浏览器保存成功需另行核对。结束后关闭演示终端和浏览器，妥善清理演示 CSV，复位整个隔离环境。保留审计记录的只追加约束。
