import { test, expect } from "../../web/node_modules/@playwright/test";

test("M7: Crew 3-tap intake, 1-tap override chip without confirmation, and Family Tracker 3-field view", async ({
  page,
  request,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (err) => errors.push(err.message));

  await page.goto("/crew", { waitUntil: "networkidle" });
  await expect(page.getByTestId("simulated-data-badge")).toContainText("SIMULATED DATA");
  await expect(page.locator("text=Decision support only.")).toBeVisible();

  // 3-tap intake: Condition -> Age -> Use GPS
  await page.getByRole("button", { name: "Stroke" }).click();
  await page.getByRole("button", { name: "Adult" }).click();
  await page.getByRole("button", { name: "Use GPS" }).click();

  await page.waitForSelector("[data-testid='top-recommendation']");
  await expect(page.locator("[data-testid='recommendation-card']").first()).toBeVisible();

  // 1-tap override on #2 without confirmation dialog
  await page.getByRole("button", { name: "Select / Override to #2" }).click();
  await page.getByRole("button", { name: "Patient Request" }).click();
  await expect(page.locator("text=Confirmed: OVERRIDE")).toBeVisible();

  // Open Family Tracker link
  const href = await page.locator("a", { hasText: "Family Link" }).getAttribute("href");
  expect(href).toMatch(/^\/family\//);

  await page.goto(href!, { waitUntil: "networkidle" });
  await expect(page.getByTestId("family-destination")).not.toBeEmpty();
  await expect(page.getByTestId("family-eta")).not.toBeEmpty();
  await expect(page.getByTestId("family-status")).not.toBeEmpty();

  // Ensure API family payload has strictly 3 keys
  const token = href!.replace("/family/", "");
  const famJson = await (await request.get(`/api/family/${token}`)).json();
  expect(Object.keys(famJson).sort()).toEqual(["destination", "eta", "status"]);

  expect(errors).toEqual([]);
});
