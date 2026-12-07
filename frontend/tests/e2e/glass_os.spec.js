import { test, expect } from '@playwright/test'

test.describe('AutoPilot 5-Screen Glass OS E2E', () => {
  test('verifies 5-screen layout, single left menu, Phase 1 fixes, and responsive viewports', async ({ page }) => {
    const consoleErrors = []
    const pageErrors = []
    const serverErrors = []

    page.on('console', (msg) => {
      if (msg.type() === 'error') {
        consoleErrors.push(msg.text())
      }
    })
    page.on('pageerror', (err) => {
      pageErrors.push(String(err))
    })
    page.on('response', (res) => {
      if (res.status() >= 500 && !res.url().includes('/api/providers/') && !res.url().includes('/api/tools/desktop_')) {
        serverErrors.push(`${res.status()} ${res.url()}`)
      }
    })

    const sidebar = page.getByRole('navigation', { name: 'Primary navigation' })

    // 1. Single Left Sidebar with 5 plain screens & no bottom tab bar
    await page.setViewportSize({ width: 1366, height: 800 })
    await page.goto('/')
    await expect(sidebar.getByRole('button')).toHaveCount(5)
    for (const label of ['Chat', 'Automations', 'Tools', 'Activity', 'Settings']) {
      await expect(sidebar.getByRole('button', { name: label })).toBeVisible()
    }
    await expect(page.getByRole('navigation', { name: 'Primary view tabs' })).toHaveCount(0)

    // Verify plain Model status chip + 3 example prompts + Recent Runs on Chat (Home)
    await expect(page.getByText(/Model:|Offline mode/i).first()).toBeVisible()
    await expect(page.getByRole('button', { name: 'What is the current date and time?', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'List files in workspace directory', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Search web for Python automation ideas', exact: true })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Recent Runs' })).toBeVisible()

    // Test Density toggle
    await page.getByLabel(/Switch density/i).click()
    await expect(page.locator('html')).toHaveAttribute('data-density', 'compact')
    await page.getByLabel(/Switch density/i).click()
    await expect(page.locator('html')).toHaveAttribute('data-density', 'comfortable')

    // Test Ctrl+K search bar shortcut & Esc
    await page.keyboard.press('Control+KeyK')
    await expect(page.getByText('Screens')).toBeVisible()
    await page.keyboard.press('Escape')

    // Send prompt from Chat home
    await page.getByRole('button', { name: 'List files in workspace directory', exact: true }).click()
    await Promise.all([
      page.waitForResponse((r) => r.url().includes('/api/tasks/execute') && r.status() === 200),
      page.getByLabel('Send message').click(),
    ])
    const lastBubble = page.locator('.glass-markdown').last()
    await expect(lastBubble).toBeVisible({ timeout: 20000 })
    const bubbleText = await lastBubble.innerText()
    expect(bubbleText).not.toMatch(/tool_calls|<tool_call>/i)

    // 2. Automations: History / Workflows / Schedules tabs
    await sidebar.getByRole('button', { name: 'Automations' }).click()
    await expect(page).toHaveURL(/\/automations/)
    await expect(page.getByRole('heading', { name: /^Automations$/ })).toBeVisible()

    // History tab
    await page.getByRole('tab', { name: /List/i }).click()
    await page.getByRole('tab', { name: /Board/i }).click()
    await page.getByRole('button', { name: /New Task/i }).click()
    await page.getByLabel('Task Prompt').fill('What is the current date and time?')
    await Promise.all([
      page.waitForResponse((r) => r.url().includes('/api/tasks/execute') && r.status() === 200),
      page.getByRole('button', { name: /Execute Task/i }).click(),
    ])
    await expect(page.getByRole('dialog', { name: 'Run New Task' })).toBeHidden()
    const detailDialog = page.getByRole('dialog').last()
    await expect(detailDialog).toBeVisible()
    await detailDialog.getByRole('button', { name: /Close drawer/i }).click()

    // Workflows tab
    await page.getByRole('tab', { name: 'Workflows' }).click()
    await expect(page).toHaveURL(/tab=workflows/)
    await page.getByRole('button', { name: /New Workflow/i }).click()
    await expect(page.locator('.react-flow')).toBeVisible()
    await page.getByLabel('Workflow name').fill('E2E Clock Flow')
    await Promise.all([
      page.waitForResponse((r) => r.url().includes('/api/workflows') && r.status() === 200),
      page.getByRole('button', { name: /^Save$/ }).click(),
    ])
    await Promise.all([
      page.waitForResponse((r) => r.url().includes('/run') && r.status() === 200),
      page.getByRole('button', { name: /Run Flow/i }).click(),
    ])
    await expect(page.getByText(/Workflow completed/i).first()).toBeVisible()
    await page.getByRole('tab', { name: /n8n Bridge/i }).click()
    await expect(page.getByText('n8n Instance Status')).toBeVisible()
    await page.getByRole('tab', { name: /Saved Flows/i }).click()
    await page.getByLabel('Delete workflow E2E Clock Flow').first().click()

    // Schedules tab
    await page.getByRole('tab', { name: 'Schedules' }).click()
    await expect(page).toHaveURL(/tab=schedules/)
    await page.getByRole('tab', { name: /Mon–Sun/i }).click()
    await expect(page.getByText('Sun', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: /New Schedule/i }).click()
    await page.getByLabel('Name').fill('E2E Job')
    await Promise.all([
      page.waitForResponse((r) => r.url().includes('/api/schedules') && r.status() === 200),
      page.getByRole('button', { name: /Save Schedule/i }).click(),
    ])
    await page.getByRole('button', { name: /E2E Job/i }).first().click()
    await page.getByRole('button', { name: /Run Now/i }).click()
    await page.getByRole('button', { name: /Pause/i }).click()
    await page.getByRole('button', { name: /^Delete$/i }).click()

    // 3. Tools: Toggle + Test Drawer
    await sidebar.getByRole('button', { name: 'Tools' }).click()
    await expect(page).toHaveURL(/\/tools$/)
    await expect(page.getByRole('heading', { name: /^Tools$/ })).toBeVisible()
    await page.getByLabel('Search tools').fill('current_datetime')
    await expect(page.getByText('current_datetime').first()).toBeVisible()
    await page.getByRole('button', { name: /^Test$/ }).first().click()
    await Promise.all([
      page.waitForResponse((r) => r.url().includes('/api/tools/current_datetime/test') && r.status() === 200),
      page.getByRole('button', { name: /Run Tool Test/i }).click(),
    ])
    await expect(page.getByText('Succeeded')).toBeVisible()
    await page.getByRole('button', { name: /Close drawer/i }).click()

    // 4. Activity: Top summary numbers + History Chart + CSV Export + Event List
    await sidebar.getByRole('button', { name: 'Activity' }).click()
    await expect(page).toHaveURL(/\/activity$/)
    await expect(page.getByRole('heading', { name: /^Activity$/ })).toBeVisible()
    await expect(page.getByText('Total Runs')).toBeVisible()
    await Promise.all([
      page.waitForResponse((r) => r.url().includes('/api/analytics?range=quarter') && r.status() === 200),
      page.getByRole('tab', { name: 'Quarter' }).click(),
    ])
    await page.getByRole('button', { name: /History Chart/i }).click()
    await expect(page.locator('.recharts-responsive-container').first()).toBeVisible()
    const [dl] = await Promise.all([
      page.waitForEvent('download'),
      page.getByRole('button', { name: /Export CSV/i }).click(),
    ])
    expect(dl.suggestedFilename()).toContain('autopilot-history-quarter.csv')
    const markAllBtn = page.getByRole('button', { name: /Mark All Read/i })
    if (await markAllBtn.isEnabled()) {
      await markAllBtn.click()
    }

    // 5. Settings: Models / Memory / Preferences tabs
    await sidebar.getByRole('button', { name: 'Settings' }).click()
    await expect(page).toHaveURL(/\/settings/)
    await expect(page.getByRole('heading', { name: /^Settings$/ })).toBeVisible()

    // Models tab: Test Ollama
    await Promise.all([
      page.waitForResponse((r) => r.url().includes('/api/providers/ollama/test') && r.status() === 200),
      page.getByRole('button', { name: /^Test$/ }).last().click(),
    ])

    // Memory tab
    await page.getByRole('tab', { name: 'Memory' }).click()
    await expect(page.getByLabel('Search memory records')).toBeVisible()

    // Preferences tab: Accent + Profile persistence
    await page.getByRole('tab', { name: 'Preferences' }).click()
    await page.getByLabel('Select accent Violet').click()
    const accentHex = await page.evaluate(() =>
      getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()
    )
    expect(accentHex.toLowerCase()).toBe('#8b5cf6')
    await page.getByLabel('Select accent Sapphire').click()

    await page.getByLabel('Display Name').fill('Mohit')
    await Promise.all([
      page.waitForResponse((r) => r.url().includes('/api/profile') && r.status() === 200),
      page.getByRole('button', { name: /Save Profile/i }).click(),
    ])
    await page.reload()
    await expect(page.getByLabel('Display Name')).toHaveValue('Mohit')
    await page.getByLabel('Display Name').fill('Operator')
    await Promise.all([
      page.waitForResponse((r) => r.url().includes('/api/profile') && r.status() === 200),
      page.getByRole('button', { name: /Save Profile/i }).click(),
    ])

    // Legacy route redirects & deleted DevUI redirect cleanly
    await page.goto('/dev/ui')
    await expect(page).toHaveURL(/\/$/)
    await page.goto('/team')
    await expect(page).toHaveURL(/\/settings\?tab=models/)
    await page.goto('/lab')
    await expect(page).toHaveURL(/\/tools$/)

    // 6. Responsive checks: 860x780 & 390x844 zero horizontal overflow
    for (const vp of [
      { width: 860, height: 780 },
      { width: 390, height: 844 },
    ]) {
      await page.setViewportSize(vp)
      await page.goto('/')
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth
      )
      expect(overflow).toBeLessThanOrEqual(4)
    }

    await page.getByLabel('Open navigation menu').click()
    await expect(page.getByLabel('Close navigation menu')).toBeVisible()
    await page.getByLabel('Close navigation menu').click()

    expect(pageErrors).toEqual([])
    expect(consoleErrors).toEqual([])
    expect(serverErrors).toEqual([])
  })
})
