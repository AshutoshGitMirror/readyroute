import { test, expect } from "../../web/node_modules/@playwright/test";

test("M6: Hospital Dashboard readiness + pre-alert + diversion and Dispatcher Console map + monsoon + closure + override", async ({
  page,
  request,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (err) => errors.push(err.message));

  // 1. Dispatcher Console loads with SIMULATED DATA badge, map, data sources, monsoon toggle, closure editor
  await page.goto("/dispatcher", { waitUntil: "networkidle" });
  await expect(page.getByTestId("simulated-data-badge")).toContainText("SIMULATED DATA");
  await expect(page.getByTestId("dispatcher-map")).toBeVisible();
  await expect(page.getByTestId("data-sources-panel")).toBeVisible();
  await expect(page.locator("text=Decision support only.")).toBeVisible();

  // Toggle Monsoon Mode ON
  const monsoonBtn = page.getByTestId("monsoon-toggle");
  await expect(monsoonBtn).toContainText("OFF");
  await monsoonBtn.click();
  await expect(monsoonBtn).toContainText("ON");

  // Add a custom flood closure zone
  await page.getByLabel("New closure zone name").fill("E2E Worli Sea Face Flood");
  await page.getByTestId("add-closure-btn").click();
  await expect(page.locator("text=E2E Worli Sea Face Flood")).toBeVisible();

  // Dispatch a demo case from Dispatcher Console
  await page.getByTestId("create-demo-case-btn").click();
  await expect(page.getByTestId("dispatcher-cases")).toContainText("stroke");

  // 2. Create a targeted case via API + tap Go so we know the assigned hospital for /hospital verification
  const createResp = await request.post("/api/cases", {
    data: {
      condition: "stroke",
      age_band: "adult",
      origin: { lat: 19.0176, lon: 72.8562 },
      ambulance_ref: "AMB-E2E",
    },
  });
  expect(createResp.ok()).toBeTruthy();
  const created = await createResp.json();
  const caseId: string = created.case.id;
  const topHospitalId: string = created.recommendation.ranked[0].hospital_id;

  const goResp = await request.post(`/api/cases/${caseId}/actions`, {
    data: { action: "go", hospital_id: topHospitalId },
  });
  expect(goResp.ok()).toBeTruthy();

  // 3. Hospital Dashboard: select assigned hospital, check pre-alert, update readiness, test diversion
  await page.goto("/hospital", { waitUntil: "networkidle" });
  await expect(page.getByTestId("simulated-data-badge")).toContainText("SIMULATED DATA");
  await page.getByTestId("hospital-selector").selectOption(topHospitalId);

  // Incoming pre-alert card visible with Prep Checklist
  const caseCard = page.getByTestId(`hospital-case-${caseId}`);
  await expect(caseCard).toBeVisible();
  await expect(caseCard).toContainText("AMB-E2E");
  await expect(caseCard).toContainText("Prep Checklist");

  // Update 10-second manual readiness form
  const beforeIcu = Number(await page.getByTestId("icu-beds-val").innerText());
  await page.getByLabel("Increase ICU beds").click();
  await expect(page.getByTestId("icu-beds-val")).toHaveText(String(beforeIcu + 1));
  await page.getByTestId("save-readiness-btn").click();
  await expect(page.locator("text=Saved simulated readiness")).toBeVisible();

  // Hospital cannot accept -> triggers diversion cleanly
  await caseCard.getByRole("button", { name: "Cannot Accept (Divert)" }).click();
  await caseCard.getByRole("button", { name: "ICU Full" }).click();
  await expect(page.locator(`text=Case ${caseId} diverted`)).toBeVisible();

  // Verify via API that case was reassigned away from topHospitalId
  const afterCase = await (await request.get(`/api/cases/${caseId}`)).json();
  expect(afterCase.case.chosen_hospital_id).not.toBe(topHospitalId);
  expect(afterCase.case.excluded_hospital_ids).toContain(topHospitalId);

  expect(errors).toEqual([]);
});
