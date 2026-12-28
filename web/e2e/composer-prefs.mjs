// 合成、偏好、导航、算力与响应式视口 E2E 回归（全部离线 mock-core）
// 用法：node e2e/composer-prefs.mjs [base]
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

  await step('1. 四工作台导航 + 旧路由兼容', async () => {
    await page.goto(base)
    const navTexts = await page.locator('nav a').allInnerTexts()
    assert.deepEqual(navTexts.map((t) => t.replace(/^.\s*/, '').trim()), ['合成', '作品', '角色', '训练', '设置'])

    await page.goto(base + 'references')
    await expect(page.getByRole('tab', { name: '参考音频' })).toHaveAttribute('aria-selected', 'true')
    await page.goto(base + 'stats')
    await expect(page.getByRole('tab', { name: '评价统计' })).toHaveAttribute('aria-selected', 'true')
    await page.goto(base + 'history')
    await expect(page.getByRole('radio', { name: '历史记录' })).toHaveAttribute('aria-checked', 'true')
  })

  await step('2. 合成页：角色 prefs 保存/恢复 + 同角色切页保留未保存参数与情绪随机 + 历史复用 + FLAC 下载', async () => {
    await page.goto(base)
    await expect(page.locator('.param-card .badge')).toHaveText('默认')
    await page.getByLabel('语速').fill('1.3')
    await page.getByLabel('分段间隔').fill('0.6')
    await expect(page.locator('.param-card .badge')).toHaveText('未保存修改')

    // 勾选情绪随机，切到「作品」再切回「合成」应保留未保存参数与情绪随机状态
    await page.getByRole('group', { name: '情绪筛选' }).getByRole('button', { name: '开心' }).click()
    await page.getByLabel(/按所选情绪随机/).check()
    await page.locator('nav a', { hasText: '作品' }).click()
    await page.locator('nav a', { hasText: '合成' }).click()
    await expect(page.getByLabel('语速')).toHaveValue('1.3')
    await expect(page.getByLabel('分段间隔')).toHaveValue('0.6')
    await expect(page.getByLabel(/按所选情绪随机/)).toBeChecked()
    await page.getByLabel(/按所选情绪随机/).uncheck()

    // 存为角色默认
    await page.getByRole('button', { name: '存为角色默认' }).click()
    await expect(page.locator('.param-card .badge')).toHaveText('已保存')
    const savedPatch = core.posts.filter((p) => p.key === 'PATCH /characters/alice/prefs').at(-1)
    assert.equal(savedPatch.body.synth_params.speed, 1.3)
    assert.equal(savedPatch.body.synth_params.fragment_interval, 0.6)

    // 切到bob再切回alice，确认从 prefs 恢复
    await page.locator('.gen-topbar').getByLabel('角色').selectOption('bob')
    await expect(page.getByLabel('语速')).toHaveValue('1')
    await page.locator('.gen-topbar').getByLabel('角色').selectOption('alice')
    await expect(page.getByLabel('语速')).toHaveValue('1.3')
    await expect(page.getByLabel('分段间隔')).toHaveValue('0.6')

    // 恢复默认
    await page.getByRole('button', { name: '恢复默认' }).click()
    await expect(page.locator('.param-card .badge')).toHaveText('默认')
    await expect(page.getByLabel('语速')).toHaveValue('1')

    // 切换到历史记录并一键复用参数与种子
    await page.getByRole('radio', { name: '历史记录' }).click()
    await expect(page.getByText('歴史から再利用するセリフ')).toBeVisible()
    await page.getByRole('button', { name: '复用参数与种子' }).click()
    await expect(page.getByRole('textbox', { name: '台词', exact: true })).toHaveValue('歴史から再利用するセリフ')
    await expect(page.getByLabel('语速')).toHaveValue('1.25')
    await expect(page.getByLabel('分段间隔')).toHaveValue('0.55')
    await page.locator('details summary', { hasText: '进阶设置' }).click()
    await expect(page.getByLabel('固定种子', { exact: true })).toBeChecked()
    await expect(page.getByLabel('固定种子值')).toHaveValue('778899')

    // 出候选并测试 FLAC 下载菜单项
    await page.getByRole('button', { name: '♫ 出候选' }).click()
    await expect(page.locator('.candidate')).toHaveCount(1)
    await page.getByRole('button', { name: '候选 c-s4 的更多操作' }).click()
    await page.getByRole('menuitem', { name: /下载 FLAC/ }).click()
    await expect.poll(() => downloadUrls.length).toBe(1)
    assert.equal(downloadUrls[0], '/audio/c-s4?format=flac')
  })

  await step('3. 主参考 3–10s 校验、情绪随机过滤短参考标签与辅助参考门控（v4 禁用、v2ProPlus 启用）', async () => {
    await page.goto(base)
    await expect(page.locator('.gen-topbar .version-picker select')).toHaveValue(ALICE_V4)
    await expect(page.locator('.aux-note')).toContainText('不支持辅助参考融合')
    await expect(page.getByRole('button', { name: '加入辅助参考 alice-ref-2' })).toBeDisabled()
    await expect(page.getByText('超出 3–10 秒，不可作主参考')).toBeVisible()
    // 仅出现在 1.4s 短参考上的「惊讶」标签不出现在情绪随机筛选按钮组中
    await expect(page.getByRole('group', { name: '情绪筛选' }).getByRole('button', { name: '惊讶' })).toHaveCount(0)

    // 切到 v2proplus，支持 aux_ref_ids（防抖写入）
    await page.locator('.gen-topbar .version-picker select').selectOption(ALICE_PP)
    const addAux = page.getByRole('button', { name: '加入辅助参考 alice-ref-2' })
    await expect(addAux).toBeEnabled()
    await addAux.click()
    await expect(page.locator('.aux-pill')).toHaveCount(1)
    await expect.poll(() => core.posts.filter((p) => p.key === 'PATCH /characters/alice/prefs' && p.body?.aux_ref_ids).length).toBeGreaterThan(0)
    const auxPatch = core.posts.filter((p) => p.key === 'PATCH /characters/alice/prefs' && p.body?.aux_ref_ids).at(-1)
    assert.deepEqual(auxPatch.body.aux_ref_ids, ['alice-ref-2'])

    // 提交生成应携带 aux_ref_ids
    await expect(page.getByRole('button', { name: '♫ 出候选' })).toBeEnabled()
    await page.getByRole('button', { name: '♫ 出候选' }).click()
    await expect.poll(() => core.posts.filter((p) => p.key === 'POST /tts/candidates/jobs').length).toBe(2)
    const genWithAux = core.posts.filter((p) => p.key === 'POST /tts/candidates/jobs').at(-1).body
    assert.deepEqual(genWithAux.aux_ref_ids, ['alice-ref-2'])

    // 切回 v4 后提交生成不发送 aux_ref_ids
    await page.locator('.gen-topbar .version-picker select').selectOption(ALICE_V4)
    await expect(page.getByRole('button', { name: '♫ 出候选' })).toBeEnabled()
    await page.getByRole('button', { name: '♫ 出候选' }).click()
    await expect.poll(() => core.posts.filter((p) => p.key === 'POST /tts/candidates/jobs').length).toBe(3)
    const genOnV4 = core.posts.filter((p) => p.key === 'POST /tts/candidates/jobs').at(-1).body
    assert.deepEqual(genOnV4.aux_ref_ids, [])
  })

  await step('7. 设置页「合成与打标偏好」与参考页联动', async () => {
    await page.goto(base + 'settings/general')
    await page.getByRole('radio', { name: 'FLAC' }).click()
    await page.getByLabel('速标对应标签（逗号分隔）').fill('欢快,愤怒,害羞,难过,平静')
    await page.goto(base + 'characters/refs')
    await expect(page.locator('.tag-keys')).toContainText('欢快')
  })

  await step('8. 算力 worker_outdated 门控：手选缺失 caps 设备后禁用提交并展示原因', async () => {
    // 先把 gpu-worker 设为空 caps，并把当前主控上参数改为非默认分段间隔
    await page.goto(base)
    await page.getByRole('button', { name: '更改' }).click()
    await page.getByRole('option', { name: /gpu-worker/ }).click()
    await expect(page.locator('.auto-c')).toContainText('这次：在 gpu-worker 上生成')
    // 模拟 gpu-worker 升级前缺失 fragment_interval 能力，调分段间隔触发重新估算
    world.compute.devices.find((d) => d.id === 'lan-gpu-worker').caps = []
    await page.getByLabel('分段间隔').fill('0.8')
    await expect(page.locator('.where .warn')).toContainText('局域网设备版本较旧，请更新后再用分段间隔')
    await expect(page.getByRole('button', { name: '♫ 出候选' })).toBeDisabled()
  })

  await step('9. 切角色参数隔离/部分覆盖 + 跨角色试用恢复 prefs + 快速 A→B→A 主参考不回退', async () => {
    // 准备：alice有已存 speed=1.35，bob后端有 speed=1.2 / fragment_interval=0.5 / temperature=0.95（不放在 /models 缓存里以测试 GET 在途编辑）
    world.prefs.alice = { slug: 'alice', default_ref: 'alice-ref-1', synth_params: { speed: 1.35 }, last_ref_id: null, aux_ref_ids: [] }
    world.prefs.bob = { slug: 'bob', default_ref: 'bob-ref-1', synth_params: { speed: 1.2, fragment_interval: 0.5, temperature: 0.95 }, last_ref_id: null, aux_ref_ids: [] }
    world.models.characters[0].prefs = world.prefs.alice
    world.models.characters[1].prefs = undefined

    await page.goto(base)
    await expect(page.getByLabel('语速')).toHaveValue('1.35')
    await page.getByLabel('语速').fill('1.45')

    // 切到bob时卡住 GET /characters/bob/prefs：应立即重置为默认值（不串用 1.45），在途仅改温度=0.65，返回后未改字段仍应用 1.2 / 0.5
    fx.holdBobPrefsGet = deferred()
    await page.locator('.gen-topbar').getByLabel('角色').selectOption('bob')
    await expect(page.getByLabel('语速')).toHaveValue('1')
    await page.getByLabel('温度').fill('0.65')
    fx.holdBobPrefsGet.resolve()
    fx.holdBobPrefsGet = null
    await expect(page.getByLabel('语速')).toHaveValue('1.2')
    await expect(page.getByLabel('分段间隔')).toHaveValue('0.5')
    await expect(page.getByLabel('温度')).toHaveValue('0.65')

    // 跨角色训练评测「试用」：当前活跃角色是bob，试用alice评测组合，应重置参数并加载alice prefs（speed=1.35，温度回默认 1）
    await page.locator('nav a', { hasText: '训练' }).click()
    await page.getByRole('button', { name: '查看评测' }).click()
    await page.getByRole('button', { name: '★ 试用' }).click()
    await expect(page.locator('.gen-topbar').getByLabel('角色')).toHaveValue('alice')
    await expect(page.getByLabel('语速')).toHaveValue('1.35')
    await expect(page.getByLabel('温度')).toHaveValue('1')

    // 快速 A→B→A：alice选新主参考 alice-ref-2 后立刻切bob（触发 flush PATCH）再切回alice，GET 必须等 PATCH 完成，主参考不回退
    world.prefs.alice.last_ref_id = null
    await page.goto(base)
    await expect(page.locator('.gen-ref-item.selected')).toContainText('おはよう')
    fx.holdAlicePrefsPatch = deferred()
    const getsBefore = fx.alicePrefsGetCount
    await page.locator('.gen-ref-item', { hasText: 'やった！' }).click()
    await page.locator('.gen-topbar').getByLabel('角色').selectOption('bob')
    await page.locator('.gen-topbar').getByLabel('角色').selectOption('alice')
    // PATCH 尚未返回，同角色的 GET 尚未发出
    assert.equal(fx.alicePrefsGetCount, getsBefore)
    fx.holdAlicePrefsPatch.resolve()
    fx.holdAlicePrefsPatch = null
    await expect.poll(() => fx.alicePrefsGetCount).toBeGreaterThan(getsBefore)
    await expect(page.locator('.gen-ref-item.selected')).toContainText('やった！')
  })

  await step('10. 默认引擎跟随「常用模型」（v2proplus 优先 + 改选 v4 / v5turbo 联动训练/作品/盲听）+ 未安装口径对齐', async () => {
    // 模拟设备仅安装 v2proplus / v2pro / v4 / v5turbo / v5dev（未安装 v1/v2/v3）
    const origEngines = world.compute.devices.map((d) => [...d.engines])
    const modern = ['v2proplus', 'v2pro', 'v4', 'v5turbo', 'v5dev']
    for (const d of world.compute.devices) d.engines = [...modern]

    await page.goto(base + 'settings/general')
    const installedGroup = page.getByRole('group', { name: '常用模型' })
    await expect(installedGroup).toContainText('v2ProPlus')
    await expect(installedGroup).toContainText('v5 Turbo')
    await expect(installedGroup).toContainText('v5 Dev')
    const missingGroup = page.getByRole('group', { name: '当前算力未安装的模型' })
    await expect(missingGroup).toContainText('v3')
    await expect(missingGroup).toContainText('未安装')

    // 初始仅勾选 v2ProPlus → 训练页默认引擎应为 v2proplus，等 /compute 加载完成后断言下拉中未安装引擎标注
    const computeLoaded = page.waitForResponse((r) => new URL(r.url()).pathname === '/compute')
    await page.goto(base + 'training')
    await computeLoaded
    await expect(page.getByLabel('引擎')).toHaveValue('v2proplus')
    await expect.poll(async () => {
      const texts = await page.getByLabel('引擎').locator('option').allInnerTexts()
      return texts[0]?.startsWith('v2ProPlus') && texts.some((t) => t.includes('v1') && t.includes('当前算力未安装'))
    }).toBe(true)

    // 多选 v4 + v2ProPlus 仍优先 v2proplus
    await page.goto(base + 'settings/general')
    await installedGroup.locator('.cpick', { hasText: /^v4$/ }).click()
    await page.goto(base + 'training')
    await expect(page.getByLabel('引擎')).toHaveValue('v2proplus')

    // 仅选 v4 → 训练页、盲听（无版本角色）、作品（无版本角色新增行）全部联动到 v4
    await page.goto(base + 'settings/general')
    await installedGroup.locator('.cpick', { hasText: 'v2ProPlus' }).click()
    await page.goto(base + 'training')
    await expect(page.getByLabel('引擎')).toHaveValue('v4')
    await expect(page.getByLabel('LoRA Rank')).toHaveValue('32')

    // 盲听：给无模型版本的角色 carol 新建盲听，A/B 边默认引擎应为 v4
    await page.goto(base + 'characters/blind')
    await page.locator('.char-list').getByRole('option', { name: /carol/ }).click()
    await page.getByRole('button', { name: '＋ 新建盲听' }).click()
    for (const side of [0, 1]) {
      const box = page.locator('.blind-side').nth(side)
      await box.locator('details summary', { hasText: '更多设置' }).click()
      await expect(box.getByLabel('引擎')).toHaveValue('v4')
    }

    // 作品页：经侧栏跳转保持当前活跃角色为无版本的 carol，添加新行默认引擎应为 v4
    await page.locator('nav a', { hasText: '作品' }).click()
    await page.getByText('第四阶段测试作品').click()
    await page.getByRole('button', { name: '＋ 添加行' }).click()
    await expect(page.locator('.line').last().locator('.w-engine')).toHaveValue('v4')

    // 改选仅 v5 Turbo → 训练 / 盲听 / 作品同步联动为 v5turbo
    await page.goto(base + 'settings/general')
    await installedGroup.locator('.cpick', { hasText: 'v5 Turbo' }).click()
    await installedGroup.locator('.cpick', { hasText: /^v4$/ }).click()
    await page.goto(base + 'training')
    await expect(page.getByLabel('引擎')).toHaveValue('v5turbo')

    await page.goto(base + 'characters/blind')
    await page.locator('.char-list').getByRole('option', { name: /carol/ }).click()
    await page.getByRole('button', { name: '＋ 新建盲听' }).click()
    await page.locator('.blind-side').nth(0).locator('details summary', { hasText: '更多设置' }).click()
    await expect(page.locator('.blind-side').nth(0).getByLabel('引擎')).toHaveValue('v5turbo')

    await page.locator('nav a', { hasText: '作品' }).click()
    await page.getByText('第四阶段测试作品').click()
    await page.getByRole('button', { name: '＋ 添加行' }).click()
    await expect(page.locator('.line').last().locator('.w-engine')).toHaveValue('v5turbo')

    // 恢复常用模型为 v2ProPlus 和原始设备引擎列表
    await page.goto(base + 'settings/general')
    await installedGroup.locator('.cpick', { hasText: 'v2ProPlus' }).click()
    await installedGroup.locator('.cpick', { hasText: 'v5 Turbo' }).click()
    world.compute.devices.forEach((d, i) => { d.engines = origEngines[i] })
  })

  await step('12. 合成页手动选云端 GPU 跑生成：/plan 携带完整上下文 + 含准备时间/单元 + 确认窗 + 云端阶段进度', async () => {
    world.compute.auto.ask_over = 0.1
    world.prefs.alice.aux_ref_ids = ['alice-ref-2']
    world.prefs.alice.last_ref_id = 'alice-ref-1'
    fx.cloudConfirmGen = true
    fx.holdCloudGenJob = deferred()

    await page.goto(base)
    await page.locator('.gen-topbar').getByLabel('角色').selectOption('alice')
    await page.locator('.gen-topbar .version-picker select').selectOption(ALICE_PP)
    await expect.poll(() => {
      const p = core.posts.filter((x) => x.key === 'POST /plan').at(-1)?.body
      return p?.character === 'alice' && p?.version === ALICE_PP && p?.gpt === 'alice-pp-e15.ckpt'
        && p?.sovits === 'alice-pp-e8.pth' && p?.ref_id === 'alice-ref-1'
        && Array.isArray(p?.aux_ref_ids) && p.aux_ref_ids.includes('alice-ref-2')
    }).toBe(true)

    await page.getByRole('button', { name: '更改' }).click()
    await page.getByRole('option', { name: /云端 L4/ }).click()
    await expect(page.locator('.auto-c')).toContainText('这次：在 云端 L4 上生成')
    await expect(page.locator('.auto-c')).toContainText('含准备约 6 分钟')
    await expect(page.locator('.auto-c')).toContainText('约 0.3 单元')

    await page.getByRole('button', { name: '♫ 出候选' }).click()
    const sheet = page.getByRole('dialog', { name: /这次约花 0\.3 单元/ })
    await expect(sheet).toBeVisible()
    await expect(sheet).toContainText('其中准备环境约 6 分钟')
    await sheet.getByRole('button', { name: '用 L4 开始' }).click()

    // 任务已提交，SSE 尚未结束前应展示云端阶段进度与设备名
    await expect(page.locator('.job-progress')).toContainText('云端 L4')
    await expect(page.locator('.job-progress')).toContainText('正在上传模型与参考音频…')
    await expect(page.locator('.job-progress')).toContainText('35%')

    const genPosts = core.posts.filter((x) => x.key === 'POST /tts/candidates/jobs').slice(-2)
    assert.equal(genPosts[0].body.compute, 'colab-L4')
    assert.equal(genPosts[1].body.approved, true)
    assert.equal(genPosts[1].body.approved_device, 'colab-L4')
    assert.equal(genPosts[1].body.approved_units, 0.3)

    fx.holdCloudGenJob.resolve()
    fx.holdCloudGenJob = null
    await expect(page.locator('.candidate')).toContainText('クラウド生成候補')
    fx.cloudConfirmGen = false
    world.compute.auto.ask_over = 2
  })

  await step('13. 窄桌面（1024px / 900px / 768px）与移动端（390px）无横向溢出巡检', async () => {
    const viewports = [
      { width: 1024, height: 800 },
      { width: 900, height: 800 },
      { width: 768, height: 900 },
      { width: 390, height: 844 },
    ]
    const routes = [
      '',
      'works',
      'characters/versions',
      'characters/refs',
      'characters/blind',
      'characters/stats',
      'training',
      'settings/general',
      'settings/library',
      'settings/compute',
      'settings/cloud',
    ]
    for (const vp of viewports) {
      await page.setViewportSize(vp)
      for (const route of routes) {
        await page.goto(base + route)
        if (route === 'works') {
          await page.getByText('第四阶段测试作品').click()
          await expect(page.locator('.line')).toHaveCount(1)
        } else if (route === 'settings/compute') {
          await page.getByRole('button', { name: '展开studio-host' }).click()
          await expect(page.locator('.speed-table').first()).toBeVisible()
        } else if (route === 'settings/cloud') {
          await page.getByRole('button', { name: '展开L4' }).click()
          await expect(page.locator('.speed-table').first()).toBeVisible()
        } else {
          await expect(page.locator('.page')).toBeVisible()
        }
        const overflow = await page.evaluate(() => ({
          docScroll: document.documentElement.scrollWidth,
          inner: window.innerWidth,
          bodyScroll: document.body.scrollWidth,
        }))
        assert.ok(
          overflow.docScroll <= overflow.inner + 1 && overflow.bodyScroll <= overflow.inner + 1,
          `横向溢出 @ ${vp.width}x${vp.height} /${route}: docScroll=${overflow.docScroll} bodyScroll=${overflow.bodyScroll} inner=${overflow.inner}`,
        )
      }
    }
    await page.setViewportSize({ width: 1400, height: 900 })
  })

  assert.deepEqual(errors, [])
  assert.deepEqual(core.unexpected, [])
  console.log('ALL COMPOSER & PREFS E2E SCENARIOS PASS')
  await page.close()
} finally {
  await browser.close()
}
