// Flat config. The local rule below shows the pattern: a lint whose message names the fix.
import tseslint from "typescript-eslint";

export default tseslint.config(
  ...tseslint.configs.strictTypeChecked,
  {
    languageOptions: { parserOptions: { projectService: true } },
    rules: {
      "no-restricted-imports": ["error", {
        paths: [{ name: "axios", message: "Use src/http/client.ts (retries, timeouts, logging) instead of axios." }],
        patterns: [{ group: ["**/internal/**"], message: "Import from the package entry point, not its internals." }],
      }],
      "no-restricted-syntax": ["error", {
        selector: "CallExpression[callee.object.name='console'][callee.property.name='log']",
        message: "Use logger from src/log.ts so logs are structured.",
      }],
    },
  },
);
