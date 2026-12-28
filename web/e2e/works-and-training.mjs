// 角色、盲听、作品、训练与存储/云端 GPU 状态 E2E 回归（全部离线 mock-core）
// 用法：node e2e/works-and-training.mjs [base]
import { chromium, expect } from '@playwright/test'
import assert from 'node:assert/strict'
import { ALICE_PP, ALICE_V4, candidate, job, planFor, weight } from './mock-core.mjs'
import { deferred, KANA_PP, setupStudioFixture, step } from './support/studio-fixture.mjs'

const base = process.argv[2] ?? 'http://127.0.0.1:5173/ui/'
const browser = await chromium.launch()

try {
  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } })
  page.setDefaultTimeout(8000)
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))

  const { world, histItem, revealedBlind, revealedResult, workDoc, statsQueries, downloadUrls, storageQueries, core, fx } = await setupStudioFixture(page)

  await step('4. 角色页：统一「已为默认」口径 + 双选盲听 PK + 盲听切角退回列表 + 胜出者设为默认 + 参考默认 + 统计切换', async () => {
    await page.goto(base + 'characters/versions')
    await expect(page.locator('.default-voice-card')).toContainText('当前默认声音')
    // 10 月训练（v2proplus）虽有该引擎自动默认，但并非角色推荐默认，其「设为默认」按钮应可点击
    const ppRow = page.locator(`.version-row[data-version-id="${ALICE_PP}"]`)
    await expect(ppRow.getByRole('button', { name: '设为默认' })).toBeEnabled()
    const v4Row = page.locator(`.version-row[data-version-id="${ALICE_V4}"]`)
    await expect(v4Row.getByRole('button', { name: '已为默认' })).toBeDisabled()

    await page.getByLabel('勾选 11 月训练 参与盲听 PK').check()
    await page.getByLabel('勾选 10 月训练 参与盲听 PK').check()
    await expect(page.locator('.pk-bar')).toBeVisible()
    await page.getByRole('button', { name: '发起盲听 PK' }).click()
    await expect(page.getByRole('tab', { name: '盲听' })).toHaveAttribute('aria-selected', 'true')
    const sides = page.locator('.blind-side .version-picker select')
    await expect(sides.nth(0)).toHaveValue(ALICE_V4)
    await expect(sides.nth(1)).toHaveValue(ALICE_PP)

    // 盲听揭晓结果页：切左侧角色到bob时应退出alice的盲听详情回到列表
    await page.getByRole('button', { name: '返回列表' }).click()
    await page.locator('.blind-item', { hasText: 'alice PK' }).click()
    await expect(page.getByRole('button', { name: '将胜出者（A）设为默认' })).toBeVisible()
    await page.locator('.char-list').getByRole('option', { name: /bob/ }).click()
    await expect(page.getByRole('button', { name: '＋ 新建盲听' })).toBeVisible()

    // 切回alice并点击「将胜出者（A）设为默认」，确认更新推荐版本且合成页自动跟随新默认
    await page.locator('.char-list').getByRole('option', { name: /alice/ }).click()
    await page.locator('.blind-item', { hasText: 'alice PK' }).click()
    await page.getByRole('button', { name: '将胜出者（A）设为默认' }).click()
    await expect(page.getByRole('status')).toContainText('已设为 alice / v2ProPlus 的默认组合')
    // 验证 A→参考音频→切 B→回盲听 不会停留在 A 的详情
    await page.getByRole('tab', { name: '参考音频' }).click()
    await page.locator('.char-list').getByRole('option', { name: /bob/ }).click()
    await page.getByRole('tab', { name: '盲听' }).click()
    await expect(page.getByRole('button', { name: '＋ 新建盲听' })).toBeVisible()
    await page.locator('.char-list').getByRole('option', { name: /alice/ }).click()

    // 切回模型版本确认 10 月训练已成为默认，且侧栏回合成页自动跟随新推荐版本 ALICE_PP
    await page.getByRole('tab', { name: '模型版本' }).click()
    await expect(page.locator(`.version-row[data-version-id="${ALICE_PP}"]`).getByRole('button', { name: '已为默认' })).toBeDisabled()
    await page.locator('nav a', { hasText: '合成' }).click()
    await expect(page.locator('.gen-topbar .version-picker select')).toHaveValue(ALICE_PP)

    // 回到参考音频子页：当角色无 last_ref_id 时更换默认参考，侧栏回合成应跟随新默认且不提交旧默认 ID
    world.prefs.alice.last_ref_id = null
    world.prefs.alice.default_ref = 'alice-ref-1'
    world.models.characters[0].default_ref = 'alice-ref-1'
    await page.goto(base)
    await expect(page.locator('.gen-ref-item.selected')).toContainText('おはよう')
    await page.locator('nav a', { hasText: '角色' }).click()
    await page.getByRole('tab', { name: '参考音频' }).click()
    const ref2Row = page.locator('.ref-row[data-id="alice-ref-2"]')
    await ref2Row.getByRole('button', { name: '设为默认' }).click()
    await expect(ref2Row.getByRole('button', { name: '已为默认' })).toBeDisabled()
    await page.locator('nav a', { hasText: '合成' }).click()
    await expect(page.locator('.gen-ref-item.selected')).toContainText('やった！')
    const genBefore = core.posts.filter((p) => p.key === 'POST /tts/candidates/jobs').length
    await page.getByRole('button', { name: '♫ 出候选' }).click()
    await expect.poll(() => core.posts.filter((p) => p.key === 'POST /tts/candidates/jobs').length).toBe(genBefore + 1)
    assert.equal(core.posts.filter((p) => p.key === 'POST /tts/candidates/jobs').at(-1).body.ref_id, null)

    // 评价统计：切换范围时立即清空旧数据进入加载态，再展示新数据
    await page.goto(base + 'characters/stats')
    await expect.poll(() => statsQueries.at(-1)).toBe('alice')
    await expect(page.locator('.summary')).toContainText('3')
    fx.holdAllStatsGet = deferred()
    await page.getByRole('radio', { name: '全部角色' }).click()
    await expect(page.getByText('正在读取统计…')).toBeVisible()
    await expect(page.locator('.summary')).toHaveCount(0)
    fx.holdAllStatsGet.resolve()
    fx.holdAllStatsGet = null
    await expect.poll(() => statsQueries.at(-1)).toBe('')
    await expect(page.locator('.summary')).toContainText('9')
  })

  await step('5. 训练页：冷开默认已有角色 + 重名 slug / 非法 batch 拦截 + 引擎默认值 & LoRA Rank + 训后评测', async () => {
    await page.goto(base + 'training')
    await expect(page.getByRole('radio', { name: '已有角色' })).toHaveAttribute('aria-checked', 'true')
    await expect(page.getByLabel('SoVITS 轮数')).toHaveValue('8')
    await expect(page.getByLabel('LoRA Rank')).toHaveCount(0)

    // 切到 v4（LoRA 引擎）自动套用 2 / 4 / 1 / LoRA Rank 32
    await page.getByLabel('引擎').selectOption('v4')
    await expect(page.getByLabel('SoVITS 轮数')).toHaveValue('2')
    await expect(page.getByLabel('SoVITS 每批')).toHaveValue('4')
    await expect(page.getByLabel('LoRA Rank')).toHaveValue('32')
    await page.getByLabel('LoRA Rank').selectOption('64')
    await page.getByRole('button', { name: '恢复此引擎默认' }).click()
    await expect(page.getByLabel('LoRA Rank')).toHaveValue('32')

    // 非法 batch=0 应被拦截
    await page.getByLabel('SoVITS 每批').fill('0')
    await expect(page.locator('.block-reason')).toContainText('SoVITS 每批大小至少为 1')
    await expect(page.getByRole('button', { name: '⚙ 提交训练' })).toBeDisabled()
    await page.getByLabel('SoVITS 每批').fill('4')

    // 「新建角色」输入重名 slug（alice）应被拦截
    await page.getByRole('radio', { name: '新建角色' }).click()
    await expect(page.locator('.block-reason')).toContainText('请输入新角色的 slug')
    await page.getByLabel('角色 slug').fill('alice')
    await expect(page.locator('.block-reason')).toContainText('该角色已存在，请改名或切到「已有角色」')
    await expect(page.getByRole('button', { name: '⚙ 提交训练' })).toBeDisabled()

    // 切回「已有角色」提交训练并验证 lora_rank=64 与训后评测「前两名盲听」
    await page.getByRole('radio', { name: '已有角色' }).click()
    await page.getByLabel('LoRA Rank').selectOption('64')
    await expect(page.getByRole('button', { name: '⚙ 提交训练' })).toBeEnabled()
    await page.getByRole('button', { name: '⚙ 提交训练' }).click()
    await expect.poll(() => core.posts.filter((p) => p.key === 'POST /train').length).toBe(1)
    assert.equal(core.posts.find((p) => p.key === 'POST /train').body.lora_rank, 64)

    await page.getByRole('button', { name: '查看评测' }).click()
    await expect(page.getByRole('button', { name: '前两名盲听' })).toBeVisible()
    await page.getByRole('button', { name: '前两名盲听' }).click()
    await expect(page.getByRole('tab', { name: '盲听' })).toHaveAttribute('aria-selected', 'true')
    await expect(page.locator('.blind-side .version-picker select').nth(0)).toHaveValue(ALICE_V4)
  })

  await step('6. 作品页：参考弹窗查看/移除辅参、过滤 3–10s 情绪、切 v4 自动清理不兼容 aux_ref_ids', async () => {
    await page.goto(base + 'works')
    await page.getByText('第四阶段测试作品').click()
    assert.equal(await page.getByPlaceholder('参考 ID（优先于情绪）').count(), 0)
    // 初始行带有 1 条辅助参考，触发按钮显示「+ 1 辅参」
    await expect(page.getByRole('button', { name: '选择参考音频' })).toContainText('+ 1 辅参')
    await page.getByRole('button', { name: '选择参考音频' }).click()
    const modal = page.getByRole('dialog', { name: /选择参考音频/ })
    await expect(modal.getByText('本行辅助参考（1）')).toBeVisible()
    // 情绪随机标签列表只包含 3–10s 参考的标签，不含 1.4s 的「惊讶」
    await modal.getByRole('radio', { name: '按情绪随机' }).click()
    await expect(modal.getByRole('button', { name: /惊讶/ })).toHaveCount(0)
    await modal.getByRole('button', { name: /开心/ }).click()
    await expect(page.getByRole('button', { name: '选择参考音频' })).toContainText('按情绪随机：开心')

    // 切到不支持 aux_ref_ids 的 v4 版本，应自动清空该行 aux_ref_ids
    await page.locator('.w-version').selectOption(ALICE_V4)
    await expect(page.getByRole('button', { name: '选择参考音频' })).not.toContainText('辅参')

    // 再次打开选单条参考，并验证短参考禁用
    await page.getByRole('button', { name: '选择参考音频' }).click()
    await modal.getByRole('radio', { name: '指定参考' }).click()
    await expect(modal.getByText('超出 3–10 秒，不可作主参考')).toBeVisible()
    await modal.locator('.gen-ref-item', { hasText: 'やった！' }).getByRole('button', { name: '选择' }).click()
    await expect(page.getByRole('button', { name: '选择参考音频' })).toContainText('参考：やった！')
  })

  await step('11. 算力 & 云端 GPU 展开速度表：显式显示具体耗时、训练速度与评测打分', async () => {
    await page.goto(base + 'settings/compute')
    await page.getByRole('button', { name: '展开studio-host' }).click()
    const hostTable = page.locator('.dev-wrap').first().locator('.speed-table')
    await expect(hostTable).toContainText('约 2.9 秒/句')
    await expect(hostTable).toContainText('约 31 秒/句')
    await expect(hostTable).toContainText('已实测')
    await expect(hostTable).toContainText('训练')
    await expect(hostTable).toContainText('约 5.5 秒/行（千句约 92 分钟）')
    await expect(hostTable).toContainText('评测打分')
    await expect(hostTable).toContainText('约 4.3 秒/条')

    await page.getByRole('tab', { name: '云端 GPU' }).click()
    await page.getByRole('button', { name: '展开L4' }).click()
    const l4Table = page.locator('.gpu-wrap').first().locator('.speed-table')
    await expect(l4Table).toContainText('v2ProPlus')
    await expect(l4Table).toContainText('约 4.0 秒/句')
    await expect(l4Table).toContainText('v5 Turbo')
    await expect(l4Table).toContainText('约 10 秒/句')
    await expect(l4Table).toContainText('v5 Dev')
    await expect(l4Table).toContainText('约 40 秒/句')
    await expect(l4Table).toContainText('训练')
    await expect(l4Table).toContainText('约 1.1 秒/行（千句约 18 分钟）')
    // 云端 GPU 的 scorer=0，不应显示评测打分行
    await expect(l4Table).not.toContainText('评测打分')
  })

  await step('14. 首轮审查回归：异步初始化不覆盖输入 + 纯 LAN 排除 + 扫参超参联动 + 作品版本加载区分 + 合成切无版本角色 + 速度表设备口径与零值边界', async () => {
    // 14a. 训练页：常用模型为仅 LAN 安装的 v1，/compute 迟到前手改 SoVITS 轮数为 12，返回后切到 v2proplus 且不覆盖 12
    const origDevicesEngines = world.compute.devices.map((d) => [...d.engines])
    const origComputeEngines = [...world.compute.engines]
    const origMiniV2Pro = { ...world.compute.devices[0].speeds.v2pro }
    for (const d of world.compute.devices) {
      d.engines = d.type === 'lan' ? ['v1'] : ['v2proplus', 'v4']
    }
    await page.evaluate(() => localStorage.setItem('commonModels', JSON.stringify(['v1'])))
    fx.holdComputeGet = deferred()
    await page.goto(base + 'training')
    await expect(page.getByLabel('引擎')).toHaveValue('v1')
    await page.getByLabel('SoVITS 轮数').fill('12')
    fx.holdComputeGet.resolve()
    fx.holdComputeGet = null
    // 排除纯 LAN 设备的 v1，自动落到 local/cloud 可用的 v2proplus，但手改的 SoVITS 轮数 12 必须保留
    await expect(page.getByLabel('引擎')).toHaveValue('v2proplus')
    await expect(page.getByLabel('SoVITS 轮数')).toHaveValue('12')
    await expect.poll(async () => {
      const texts = await page.getByLabel('引擎').locator('option').allInnerTexts()
      return texts.some((t) => t.includes('v1') && t.includes('当前算力未安装'))
    }).toBe(true)

    // 14b. 扫参：勾选 v4 时自动同步首组为 v4 默认超参（2），手改为 5 后切引擎不再覆盖
    await page.getByRole('radio', { name: '扫参' }).click()
    await page.locator('.cpick', { hasText: /^v4$/ }).click()
    await expect(page.getByLabel('组合 1 SoVITS 轮数')).toHaveValue('2')
    await page.getByLabel('组合 1 SoVITS 轮数').fill('5')
    await page.locator('.cpick', { hasText: 'v2ProPlus' }).click()
    await page.locator('.cpick', { hasText: /^v4$/ }).click()
    await expect(page.getByLabel('组合 1 SoVITS 轮数')).toHaveValue('5')

    // 恢复设备引擎与常用模型为 v2proplus
    world.compute.devices.forEach((d, i) => { d.engines = origDevicesEngines[i] })
    await page.evaluate(() => localStorage.setItem('commonModels', JSON.stringify(['v2proplus'])))

    // 14c. 盲听：carol 版本列表（空列表）延迟返回时，不覆盖用户已手动编辑的 A 侧，未编辑的 B 侧照常补默认
    await page.goto(base + 'characters/blind')
    await page.locator('.char-list').getByRole('option', { name: /carol/ }).click()
    fx.holdMioVersionsGet = deferred()
    await page.getByRole('button', { name: '＋ 新建盲听' }).click()
    const sideA = page.locator('.blind-side').nth(0)
    const sideB = page.locator('.blind-side').nth(1)
    await sideA.locator('details summary', { hasText: '更多设置' }).click()
    await sideA.getByLabel('引擎').selectOption('v5dev')
    fx.holdMioVersionsGet.resolve()
    fx.holdMioVersionsGet = null
    await expect(sideA.getByLabel('引擎')).toHaveValue('v5dev')
    await sideB.locator('details summary', { hasText: '更多设置' }).click()
    await expect(sideB.getByLabel('引擎')).toHaveValue('v2proplus')

    // 14d. 合成页：从有 v4 推荐版本的alice切到无版本的 carol 时，引擎重置为 preferredEngine（v2proplus），不残留 v4
    await page.goto(base)
    await page.locator('.gen-topbar').getByLabel('角色').selectOption('alice')
    await page.locator('.gen-topbar .version-picker select').selectOption(ALICE_V4)
    await page.locator('.gen-topbar').getByLabel('角色').selectOption('carol')
    await page.locator('details summary', { hasText: '进阶设置' }).click()
    await expect(page.locator('details').filter({ hasText: '进阶设置' }).getByLabel('引擎')).toHaveValue('v2proplus')

    // 14e. 作品页：版本请求挂起尚未返回时，新增行复用合成页已缓存的 alice 推荐版本（ALICE_PP）
    await page.locator('.gen-topbar').getByLabel('角色').selectOption('alice')
    await expect(page.locator('.gen-topbar .version-picker select')).toHaveValue(ALICE_PP)
    fx.holdAliceVersionsGet = deferred()
    await page.locator('nav a', { hasText: '作品' }).click()
    await page.getByText('第四阶段测试作品').click()
    await page.getByRole('button', { name: '＋ 添加行' }).click()
    // 未等 /characters/alice/versions 返回，刚添加的行已复用缓存版本（ALICE_PP → 引擎 v2proplus）
    await expect(page.locator('.line')).toHaveCount(2)
    fx.holdAliceVersionsGet.resolve()
    fx.holdAliceVersionsGet = null
    await expect(page.locator('.line').last().locator('.w-version')).toHaveValue(ALICE_PP)

    // 14f. 速度表：主控 compute.engines 仅含 v2proplus 时，云端 L4 仍展示自身 v4 / v5 Turbo / v5 Dev；sec_per_item=0 统一按未测处理
    world.compute.engines = ['v2proplus']
    world.compute.devices[0].speeds.v2pro = { sec_per_item: 0, source: 'measured' }
    await page.evaluate(() => localStorage.setItem('commonModels', JSON.stringify(['v2proplus', 'v4'])))

    await page.goto(base + 'settings/compute')
    await page.getByRole('button', { name: '展开studio-host' }).click()
    const v2ProRow = page.locator('.dev-wrap').first().locator('.speed-table tbody tr', { hasText: /^v2Pro\b/ })
    await expect(v2ProRow).toContainText('未测')
    await expect(v2ProRow).not.toContainText('已实测')
    await expect(v2ProRow.locator('.sic.none')).toHaveCount(1)
    await expect(v2ProRow.locator('.sic.fast')).toHaveCount(0)

    await page.getByRole('tab', { name: '云端 GPU' }).click()
    const l4Wrap = page.locator('.gpu-wrap').first()
    // 收起态应展示 L4 自身的 v4 常用模型速度图标（不被主控 compute.engines 过滤掉）
    await expect(l4Wrap.locator('.gpur .speed')).toContainText('v4')
    await page.getByRole('button', { name: '展开L4' }).click()
    const l4Table = l4Wrap.locator('.speed-table')
    await expect(l4Table).toContainText('v4')
    await expect(l4Table).toContainText('v5 Turbo')
    await expect(l4Table).toContainText('v5 Dev')

    // 恢复现场
    world.compute.engines = origComputeEngines
    world.compute.devices[0].speeds.v2pro = origMiniV2Pro
    await page.evaluate(() => localStorage.setItem('commonModels', JSON.stringify(['v2proplus'])))

    // 14g. 盲听发起 /plan 携带 cloud_capable: false，选择器里云端 GPU 置灰且提示「不支持这项任务」
    await page.goto(base + 'characters/blind')
    await page.locator('.char-list').getByRole('option', { name: /alice/ }).click()
    await page.getByRole('button', { name: '＋ 新建盲听' }).click()
    await expect.poll(() => core.posts.filter((x) => x.key === 'POST /plan' && x.body?.cloud_capable === false).length).toBeGreaterThan(0)
    await page.getByRole('button', { name: '更改' }).click()
    const cloudOpt = page.getByRole('option', { name: /云端 L4/ })
    await expect(cloudOpt).toHaveAttribute('aria-disabled', 'true')
    await expect(cloudOpt).toContainText('不支持这项任务')
  })

  await step('15. 云端 GPU 状态同步（生成/退回排队/训练/热机保留中/防旧响应覆盖）+ 低磁盘提示 + 设置 → 资料库空间占用（Drive/本机/重新统计/切库清空重扫/404 降级/390px 无溢出）', async () => {
    const GB = 1024 ** 3
    const l4 = world.compute.devices.find((d) => d.id === 'colab-L4')
    const studioHost = world.compute.devices.find((d) => d.id === 'local')
    const originalHostDiskFree = studioHost.disk_free_bytes
    const origLibrary = structuredClone(world.library)
    const origStorage = structuredClone(world.storage)

    // 15a. 云端生成任务运行中：任务提交进入活跃态时主动刷新 /compute，状态栏即时显示「云端 L4 正在生成」而非「云端 GPU 未开」
    world.compute.auto.ask_over = 0.1
    fx.cloudConfirmGen = true
    fx.cloudLiveStatus = true
    fx.cloudRequeueStage = true
    fx.holdCloudGenJob = deferred()
    await page.goto(base)
    await expect(page.locator('.gw-label')).toContainText('云端 GPU 未开')
    await page.getByRole('button', { name: '更改' }).click()
    await page.getByRole('option', { name: /云端 L4/ }).click()
    await page.getByRole('button', { name: '♫ 出候选' }).click()
    const sheet = page.getByRole('dialog', { name: /这次约花/ })
    await sheet.getByRole('button', { name: '用 L4 开始' }).click()

    // 任务从 running 退回 queued 时，也必须触发 /compute 刷新（云端 L4 从 正在生成 → 唤醒中）
    await expect(page.locator('.gw-label')).toContainText('云端 L4 唤醒中')
    await expect(page.locator('.gw-label')).not.toContainText('云端 GPU 未开')

    // 切到设置 → 算力，确认云端 GPU 行显示活跃状态而非「未开」
    await page.locator('nav a', { hasText: '设置' }).click()
    await page.getByRole('tab', { name: '算力' }).click()
    await expect(page.locator('.dev-cloud .st')).toContainText('云端 L4 唤醒中')
    await expect(page.locator('.dev-cloud .st .dot.busy')).toHaveCount(1)

    // 迟到的旧 /compute 响应不能覆盖更新后的新状态：先发一个挂起的旧请求（快照为「正在生成」），再触发新请求（返回「保留中」），放行旧请求后仍保持「保留中」
    const staleSnapshot = structuredClone(world.compute)
    staleSnapshot.devices.find((d) => d.id === 'colab-L4').status = 'busy'
    staleSnapshot.devices.find((d) => d.id === 'colab-L4').activity = '正在生成'
    staleSnapshot.devices.find((d) => d.id === 'colab-L4').warm = 0
    const slowGate = deferred()
    fx.holdSlowComputeOnce = { gate: slowGate, snapshot: staleSnapshot }
    await page.getByRole('button', { name: '刷新连接' }).click()
    await expect.poll(() => fx.holdSlowComputeOnce).toBe(null)

    // 任务结束进入终态，服务端切为 idle + warm=1，前端自动发新 /compute，状态栏与算力页变为「云端 L4 保留中」
    fx.holdCloudGenJob.resolve()
    fx.holdCloudGenJob = null
    await expect(page.locator('.gw-label')).toContainText('云端 L4 保留中')
    await expect(page.locator('.dev-cloud .st')).toContainText('云端 L4 保留中')
    await expect(page.locator('.dev-cloud .st .dot.ok')).toHaveCount(1)

    // 放行早先挂起的慢 /compute 响应，不应将状态回退为「云端 L4 正在生成」
    slowGate.resolve()
    await page.waitForTimeout(150)
    await expect(page.locator('.gw-label')).toContainText('云端 L4 保留中')
    await expect(page.locator('.dev-cloud .st')).toContainText('云端 L4 保留中')

    fx.cloudConfirmGen = false
    fx.cloudLiveStatus = false
    world.compute.auto.ask_over = 2

    // 云端训练状态（status='training', activity='正在训练'）
    l4.status = 'training'
    l4.activity = '正在训练'
    l4.warm = 0
    await page.getByRole('button', { name: '刷新连接' }).click()
    await expect(page.locator('.gw-label')).toContainText('云端 L4 正在训练')
    await expect(page.locator('.dev-cloud .st')).toContainText('云端 L4 正在训练')
    await page.getByRole('tab', { name: '云端 GPU' }).click()
    await expect(page.locator('.gpu-wrap').first()).toContainText('正在训练')

    // 释放热机与任务，恢复「云端 GPU 未开」/「未开」
    l4.status = 'idle'
    l4.activity = null
    l4.warm = 0
    await page.getByRole('button', { name: '刷新连接' }).click()
    await expect(page.locator('.gw-label')).toContainText('云端 GPU 未开')
    await page.getByRole('tab', { name: '算力' }).click()
    await expect(page.locator('.dev-cloud .st')).toContainText('未开')

    // 15b. 主控磁盘剩余 < 20 GB（十进制 20_000_000_000）：状态栏橙色提示 + 算力页展开区下方显示本机可用空间与缓存占用
    studioHost.disk_free_bytes = Math.round(12.5 * GB)
    await page.getByRole('button', { name: '刷新连接' }).click()
    await expect(page.locator('.statusbar .disk-warn')).toContainText('磁盘剩余 12.5 GB')
    await page.getByRole('button', { name: '展开studio-host' }).click()
    const devDisk = page.locator('.dev-wrap').first().locator('.dev-disk')
    await expect(devDisk).toContainText('本机可用空间')
    await expect(devDisk).toContainText('12.5 GB')
    await expect(devDisk).toContainText('共 512 GB')
    await expect(devDisk).toContainText('缓存占用')
    await expect(devDisk).toContainText('18.4 GB')
    await expect(devDisk.locator('b.warn')).toContainText('12.5 GB')

    // 15c. 设置 → 资料库「空间占用」卡片：Google Drive 客观文案、分段占比条、明细、单段整盘进度条与「重新统计」
    storageQueries.length = 0
    await page.locator('.statusbar .disk-warn').click()
    await expect(page.getByRole('tab', { name: '资料库' })).toHaveAttribute('aria-selected', 'true')
    const libBlock = page.getByTestId('storage-library')
    await expect(libBlock).toContainText('资料库占用')
    await expect(libBlock).toContainText('Google Drive')
    await expect(libBlock).toContainText('文件总大小 24.6 GB')
    await expect(libBlock).toContainText('本机占用 4.2 GB')
    await expect(libBlock).not.toContainText('其余仅在云端')
    for (const label of ['模型权重', '训练数据集', '训练产出', '作品音频', '参考音频', '其他']) {
      await expect(libBlock).toContainText(label)
    }
    assert.ok((await libBlock.locator('.storage-seg').count()) >= 6)

    const localBlock = page.getByTestId('storage-local')
    await expect(localBlock).toContainText('主控本机存储（studio-host）')
    await expect(localBlock).toContainText('剩余 128 GB / 共 512 GB')
    // 磁盘使用条只用整盘 used_bytes / total_bytes 单段展示
    await expect(localBlock.locator('.disk-bar .storage-seg')).toHaveCount(1)
    await expect(localBlock).toContainText('TTS Studio 本机占用')
    await expect(localBlock).toContainText('18.4 GB')
    for (const label of ['语音引擎与基础模型', '数据集解包缓存', '历史音频与运行数据', '训练暂存', '缓存模型']) {
      await expect(localBlock).toContainText(label)
    }

    // 点击「重新统计」触发 GET /system/storage?refresh=true 并更新数据
    await page.getByRole('button', { name: '重新统计' }).click()
    await expect.poll(() => storageQueries.at(-1)).toBe('true')
    await expect(libBlock).toContainText('本机占用 4.5 GB')

    // 主控本机磁盘 < 20 GB 时标橙色提醒
    world.storage.disk.free_bytes = Math.round(14.2 * GB)
    world.storage.disk.used_bytes = world.storage.disk.total_bytes - world.storage.disk.free_bytes
    await page.getByRole('button', { name: '重新统计' }).click()
    await expect(localBlock).toContainText('剩余 14.2 GB / 共 512 GB')
    await expect(localBlock.locator('.storage-meta.warn')).toContainText('空间不足')

    // 桌面 1400px 与 390px 移动端检查资料库空间占用与算力页（含云端活跃 + 展开磁盘）均无横向溢出
    l4.status = 'training'
    l4.activity = '正在训练'
    await page.getByRole('button', { name: '刷新连接' }).click()
    for (const vp of [{ width: 1400, height: 900 }, { width: 390, height: 844 }]) {
      await page.setViewportSize(vp)
      for (const tabName of ['资料库', '算力']) {
        await page.getByRole('tab', { name: tabName }).click()
        if (tabName === '算力') {
          const btn = page.getByRole('button', { name: /studio-host/ }).first()
          if ((await btn.getAttribute('aria-expanded')) === 'false') await btn.click()
        }
        const ov = await page.evaluate(() => ({
          docScroll: document.documentElement.scrollWidth,
          bodyScroll: document.body.scrollWidth,
          inner: window.innerWidth,
        }))
        assert.ok(
          ov.docScroll <= ov.inner + 1 && ov.bodyScroll <= ov.inner + 1,
          `步骤 15 横向溢出 @ ${vp.width}x${vp.height} ${tabName}: doc=${ov.docScroll} body=${ov.bodyScroll} inner=${ov.inner}`,
        )
      }
    }
    await page.setViewportSize({ width: 1400, height: 900 })

    // 切库成功后立即清空旧存储并强制 refresh=true，即使后续 reloadModels() 失败也不受阻塞
    await page.getByRole('tab', { name: '资料库' }).click()
    const storageGate = deferred()
    fx.holdStorageRefresh = storageGate
    fx.failModelsOnce = true
    const refreshCountBefore = storageQueries.filter((q) => q === 'true').length
    await page.getByRole('button', { name: '更改…' }).click()
    await page.getByLabel('资料库文件夹').fill('/Users/demo/local-lib')
    await page.getByRole('button', { name: '使用这个文件夹' }).click()
    // 立即清空旧存储卡片进入加载态，并已发出 GET /system/storage?refresh=true
    await expect(page.getByText('正在统计空间占用…')).toBeVisible()
    await expect(page.getByTestId('storage-library')).toHaveCount(0)
    await expect.poll(() => storageQueries.filter((q) => q === 'true').length).toBe(refreshCountBefore + 1)
    storageGate.resolve()
    // 收到新本地资料库统计：直接显示总大小 3.2 GB，无 Google Drive 文案
    await expect(libBlock).toContainText('3.2 GB')
    await expect(libBlock).not.toContainText('Google Drive')
    await expect(libBlock).not.toContainText('本机占用')
    // 收起模拟 reloadModels 失败留下的错误条
    if (await page.locator('.error-bar').count()) {
      await page.getByRole('button', { name: '收起错误' }).click()
    }

    // 老主控返回 404 时静默降级不报错
    world.storage = null
    await page.goto(base + 'settings/library')
    await expect(page.locator('h5', { hasText: '位置' })).toBeVisible()
    await expect(page.getByTestId('storage-library')).toHaveCount(0)
    await expect(page.locator('.error-bar')).toHaveCount(0)

    // 恢复现场
    studioHost.disk_free_bytes = originalHostDiskFree
    l4.status = 'idle'
    l4.activity = null
    l4.warm = 0
    world.library = origLibrary
    world.storage = origStorage
  })

  assert.deepEqual(errors, [])
  assert.deepEqual(core.unexpected, [])
  console.log('ALL WORKS & TRAINING E2E SCENARIOS PASS')
  await page.close()
} finally {
  await browser.close()
}
