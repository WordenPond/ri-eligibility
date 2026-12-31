import AxeBuilder from '@axe-core/playwright';
import { expect, test as base, type Page } from '@playwright/test';

/** Firefox asks for a site icon by itself, which the policy manual's policy refuses. No page did. */
const BROWSERS_OWN = /\/favicon\.ico because it violates.*FaviconLoader\.sys\.mjs/;

/** Playwright's test, which also fails on anything a browser reports as an error: a script that
 * throws, or something the content security policy blocked. */
export const test = base.extend<{ quiet: void }>({
  quiet: [
    async ({ page }, use) => {
      const errors: string[] = [];
      page.on('console', (m) => {
        if (m.type() === 'error' && !BROWSERS_OWN.test(m.text()))
          errors.push(`console: ${m.text()}`);
      });
      page.on('pageerror', (e) => errors.push(`page: ${e.message}`));
      await use();
      expect(errors, 'errors the browser reported').toEqual([]);
    },
    { auto: true },
  ],
});

/** No accessibility problem that axe can find on this page (WCAG 2.1 A and AA). */
export async function expectAccessible(page: Page): Promise<void> {
  const { violations } = await new AxeBuilder({ page })
    // Otherwise each check opens a blank page, which gets a video of its own. The app has no frames
    // from other sites, which is all that this leaves out.
    .setLegacyMode()
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .analyze();
  const found = violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(' ')}`);
  expect(found, `axe on ${page.url()}`).toEqual([]);
}

export { expect };
