import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

const root = new URL('../../', import.meta.url);

function json(path) {
  return JSON.parse(readFileSync(new URL(path, root), 'utf8'));
}

test('install icons exist at their declared sizes', () => {
  const manifest = json('public/manifest.webmanifest');
  assert.equal(manifest.display, 'standalone');
  assert.equal(manifest.start_url, '/overview');
  for (const [size, purpose] of [[192, 'any'], [512, 'any'], [512, 'maskable']]) {
    const icon = manifest.icons.find((entry) => entry.sizes === size + 'x' + size && entry.purpose === purpose);
    assert.ok(icon, 'missing ' + purpose + ' icon at ' + size + 'px');
    const png = readFileSync(new URL('public' + icon.src, root));
    assert.equal(png.toString('ascii', 12, 16), 'IHDR');
    assert.equal(png.readUInt32BE(16), size);
    assert.equal(png.readUInt32BE(20), size);
  }
});

test('the service worker only caches build assets and app pages', () => {
  const config = json('ngsw-config.json');
  assert.deepEqual(config.dataGroups ?? [], []);
  assert.deepEqual(config.navigationUrls, [
    '/', '/overview', '/accounts', '/physical-assets', '/investments', '/investments/company/**', '/transactions', '/cash-flow', '/budget', '/reports', '/taxes',
    '/recurring', '/review', '/goals', '/goals/**', '/debts', '/categories', '/sharing', '/settings', '/settings/**', '/admin', '/admin/**', '/sign-in',
  ]);
  assert.deepEqual(config.assetGroups.flatMap((group) => group.resources.files),
    ['/index.html', '/privacy.html', '/terms.html', '/*.js', '/*.css', '/media/*.woff2', '/daymark.svg', '/manifest.webmanifest', '/icons/*.png']);
  assert.ok(config.assetGroups.every((group) => !group.resources.urls?.length));
});

test('legal pages are standalone Danish documents', () => {
  for (const [filename, title, otherPage] of [
    ['privacy', 'Privatlivspolitik', 'terms'],
    ['terms', 'Brugsvilkår', 'privacy'],
  ]) {
    const html = readFileSync(new URL(`public/${filename}.html`, root), 'utf8');
    assert.match(html, /<html lang="da">/);
    assert.ok(html.includes(`<h1>${title}</h1>`));
    assert.ok(html.includes(`href="${otherPage}.html"`));
    assert.doesNotMatch(html, /<script\b|<app-root\b/i);
  }
});
