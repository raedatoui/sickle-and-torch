import { test as base, expect, type Page } from '@playwright/test';

const HOST = 'sickleandtorch.localhost';
const CALLABLE = 'https://us-central1-demo-sickleandtorch.cloudfunctions.net/join_the_mob';

// reCAPTCHA is blocked like everything outside the stack. This stands in for its script: without it App Check
// never answers and the form never sends its call.
const RECAPTCHA_STUB = `
    window.grecaptcha = { ready: (run) => run(), render: () => 'stub', execute: () => Promise.resolve('stub-token') };
    document.currentScript?.onload?.(new Event('load'));
`;

// Nothing leaves the stack: App Check, analytics and the rest are aborted, and no page may throw.
const test = base.extend<{ errors: string[] }>({
    errors: [
        async ({ page }, use) => {
            const errors: string[] = [];
            page.on('pageerror', (error) => errors.push(error.message));
            await page.route(
                (url) => url.hostname !== HOST,
                (route) => route.abort()
            );
            await page.route('https://www.google.com/recaptcha/api.js*', (route) =>
                route.fulfill({ contentType: 'text/javascript', body: RECAPTCHA_STUB })
            );
            await use(errors);
            expect(errors).toEqual([]);
        },
        { auto: true },
    ],
});

/** Answers the callable in the Functions protocol and returns the bodies that the page sent. */
async function answerCall(page: Page, status: number, body: object) {
    const sent: unknown[] = [];
    await page.route(CALLABLE, async (route) => {
        const headers = { 'access-control-allow-origin': '*', 'access-control-allow-headers': '*' };
        if (route.request().method() === 'OPTIONS') return route.fulfill({ status: 204, headers });
        sent.push(route.request().postDataJSON());
        await route.fulfill({ status, headers, json: body });
    });
    return sent;
}

async function join(page: Page, email: string) {
    await page.goto('/');
    const field = page.getByPlaceholder('Enter your email').first();
    await field.fill(email);
    // The button pulses (scales) forever, so Playwright never sees it hold still.
    await page.addStyleTag({ content: '.btn-mob { animation: none; }' });
    await page.getByRole('button', { name: 'Join The Mob' }).first().click();
    return field;
}

test('the home page has its sections and store links', async ({ page }) => {
    await page.goto('/');
    await expect(page).toHaveTitle('Sickle & Torch - Zero Level Heroes');
    await expect(page.getByRole('heading', { name: 'ZERO LEVEL HEROES' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Pick Your System' })).toBeVisible();
    await expect(page.locator('#adventures').getByRole('heading', { level: 3, name: /Thrall Hold|Chapel|Citadel|Alcazar/ })).toHaveCount(4);
    await expect(page.getByRole('link', { name: 'DriveThruRPG' }).first()).toHaveAttribute('href', /^https:\/\/www\.drivethrurpg\.com\//);
    await expect(page.getByRole('link', { name: 'Kickstarter' }).first()).toHaveAttribute('href', /^https:\/\/www\.kickstarter\.com\//);
});

test('every image and font on the page loads', async ({ page }) => {
    const missing: string[] = [];
    page.on('response', (response) => {
        const url = new URL(response.url());
        // Hosting answers an unknown address with the home page, so a missing file is a 200 with HTML.
        const isPage = response.headers()['content-type']?.startsWith('text/html') && url.pathname !== '/';
        if (url.hostname === HOST && (!response.ok() || isPage) && response.status() !== 304) missing.push(url.pathname);
    });
    await page.goto('/');
    const images = page.locator('img');
    expect(await images.count()).toBeGreaterThan(20);
    for (const image of await images.all()) {
        await image.scrollIntoViewIfNeeded();
        await expect
            .poll(() => image.evaluate((node: HTMLImageElement) => node.complete && node.naturalWidth > 0), {
                message: (await image.getAttribute('src')) ?? '',
            })
            .toBe(true);
    }
    // The background is a CSS image, so it is not in the list above.
    expect((await page.request.get('/backgrounds/bg.webp')).headers()['content-type']).toBe('image/webp');
    await page.evaluate(() => document.fonts.ready);
    expect(await page.evaluate(() => [...document.fonts].filter((font) => font.status === 'error').map((font) => font.family))).toEqual([]);
    expect(missing).toEqual([]);
});

test('the form sends the address and says it joined', async ({ page }) => {
    const sent = await answerCall(page, 200, { result: { status: 200, response: { id: '1', message: 'Queued' } } });
    await join(page, 'owner@example.com');
    await expect(page.getByRole('button', { name: 'JOINED!' })).toBeVisible();
    expect(sent).toEqual([{ data: { email: 'owner@example.com' } }]);
});

test('the form says that an address is invalid', async ({ page }) => {
    await answerCall(page, 400, { error: { status: 'INVALID_ARGUMENT', message: 'Invalid email address: no @-sign' } });
    const field = await join(page, 'owner');
    await expect(page.getByRole('button', { name: 'Invalid email' })).toBeVisible();
    await expect(field).toHaveValue('');
});
