import { readFileSync } from 'node:fs';
import { URL, fileURLToPath } from 'node:url';
import js from '@eslint/js';
import reactHooks from 'eslint-plugin-react-hooks';
import YAML from 'yaml';
import tseslint from 'typescript-eslint';

// 阈值与后端共用 config/gates.yaml，避免前端再维护一份数字。
const gatesPath = fileURLToPath(new URL('../config/gates.yaml', import.meta.url));
const frontendGates = YAML.parse(readFileSync(gatesPath, 'utf8')).frontend_gates ?? {};

export default tseslint.config(
  { ignores: ['dist/**', 'coverage/**'] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ['**/*.{ts,tsx}'],
    plugins: { 'react-hooks': reactHooks },
    rules: {
      ...reactHooks.configs.recommended.rules,
      'no-empty': ['error', { allowEmptyCatch: true }],
    },
  },
  {
    files: ['**/*.ts'],
    rules: {
      // JSX 条件渲染会被 complexity 计入，故只对纯逻辑 .ts 文件卡阈值。
      // .tsx 的复杂度由 scripts/check_complexity.py 用认知复杂度统一管，
      // 两处各管一半会让「阈值从哪来」变成要猜的事。
      complexity: ['error', frontendGates.complexity_threshold ?? 10],
    },
  },
  {
    files: ['src/**/*.{ts,tsx}'],
    ignores: ['src/**/*.test.{ts,tsx}'],
    rules: {
      // 所有前端文件统一受 max-lines 约束；拆分后不再保留存量豁免。
      'max-lines': [
        'error',
        {
          max: frontendGates.max_lines ?? 500,
          skipBlankLines: true,
          skipComments: true,
        },
      ],
    },
  },
);
