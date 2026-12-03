import { expect, test as base } from "@playwright/test";
import { appFor, type AppDef } from "./apps";
import { ApiStub, stubApi } from "./stub-api";

interface Fixtures {
  readonly app: AppDef;
  readonly api: ApiStub;
}

/**
 * `api` stubs `/api/v1/**` for the page and, after each test, fails if the app asked for a path the
 * stub does not know (a contract drift signal). `app` is the definition of the current project.
 */
export const test = base.extend<Fixtures>({
  app: async ({}, use, testInfo) => {
    await use(appFor(testInfo.project.name));
  },
  // auto: the stub must be installed even in tests that never name `api`; otherwise requests reach a real API.
  api: [
    async ({ page }, use) => {
      const stub = await stubApi(page);
      await use(stub);
      expect(
        stub.unhandled,
        "requests to paths the stub does not serve",
      ).toEqual([]);
    },
    { auto: true },
  ],
});

export { expect };
