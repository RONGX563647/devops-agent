#!/usr/bin/env node
/* eslint-disable no-undef -- Node 脚本，不在浏览器环境运行。 */
/* 旧样式表只减不增：每阶段把阈值下调，避免迁移期继续往 styles.css 里堆样式。 */
import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const root = dirname(dirname(fileURLToPath(import.meta.url)));
const cssPath = join(root, 'src/styles.css');
const budgetPath = join(root, 'css-budget.json');
const lines = readFileSync(cssPath, 'utf8').split('\n').length;
const budget = JSON.parse(readFileSync(budgetPath, 'utf8'));

if (process.argv.includes('--update')) {
  budget.maxLines = lines;
  writeFileSync(budgetPath, `${JSON.stringify(budget, null, 2)}\n`);
  console.log(`css budget updated: ${lines}`);
  process.exit(0);
}

if (lines > budget.maxLines) {
  console.error(
    `styles.css 超预算：${lines} 行 > ${budget.maxLines} 行。` +
      ' 新样式请写 Tailwind；确需下调预算时运行 --update 并说明原因。',
  );
  process.exit(1);
}
console.log(`css budget ok: ${lines}/${budget.maxLines}`);
