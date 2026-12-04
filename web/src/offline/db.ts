import type { Case, HospitalsResponse, Recommendation } from "../types";

const DB_NAME = "readyroute_offline_db";
const DB_VERSION = 1;
const STORE_CACHE = "cached_state";
const STORE_OUTBOX = "action_outbox";

export interface OutboxAction {
  id?: number;
  caseId: string;
  action: "go" | "arrived" | "close" | "override";
  hospital_id?: string | null;
  reason_code?: string | null;
  idempotency_key: string;
  created_at: string;
}

export interface CachedCrewState {
  caseData: Case;
  recommendation: Recommendation;
  familyToken?: string | null;
  cachedAt: string;
}

function openDB(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, DB_VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(STORE_CACHE)) {
        db.createObjectStore(STORE_CACHE);
      }
      if (!db.objectStoreNames.contains(STORE_OUTBOX)) {
        db.createObjectStore(STORE_OUTBOX, { keyPath: "id", autoIncrement: true });
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

// Serialize IndexedDB outbox writes sequentially so rapid offline Go -> Arrived always preserve order
let writeChain: Promise<unknown> = Promise.resolve();

export function saveCachedCrewState(state: CachedCrewState): Promise<void> {
  try {
    localStorage.setItem("rr_crew_state", JSON.stringify(state));
  } catch {
    // ignore storage quota errors
  }
  const task = writeChain.then(async () => {
    const db = await openDB();
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(STORE_CACHE, "readwrite");
      tx.objectStore(STORE_CACHE).put(state, "latest_crew_state");
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
    db.close();
  });
  writeChain = task.catch(() => undefined);
  return task;
}

export async function loadCachedCrewState(): Promise<CachedCrewState | null> {
  try {
    const db = await openDB();
    const val = await new Promise<CachedCrewState | null>((resolve, reject) => {
      const tx = db.transaction(STORE_CACHE, "readonly");
      const req = tx.objectStore(STORE_CACHE).get("latest_crew_state");
      req.onsuccess = () => resolve((req.result as CachedCrewState | undefined) ?? null);
      req.onerror = () => reject(req.error);
    });
    db.close();
    if (val) return val;
  } catch {
    // fall through to localStorage
  }
  try {
    const raw = localStorage.getItem("rr_crew_state");
    return raw ? (JSON.parse(raw) as CachedCrewState) : null;
  } catch {
    return null;
  }
}

export function saveCachedHospitals(data: HospitalsResponse): Promise<void> {
  const task = writeChain.then(async () => {
    const db = await openDB();
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(STORE_CACHE, "readwrite");
      tx.objectStore(STORE_CACHE).put(data, "hospitals_snapshot");
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
    db.close();
  });
  writeChain = task.catch(() => undefined);
  return task;
}

export async function loadCachedHospitals(): Promise<HospitalsResponse | null> {
  try {
    const db = await openDB();
    const val = await new Promise<HospitalsResponse | null>((resolve, reject) => {
      const tx = db.transaction(STORE_CACHE, "readonly");
      const req = tx.objectStore(STORE_CACHE).get("hospitals_snapshot");
      req.onsuccess = () => resolve((req.result as HospitalsResponse | undefined) ?? null);
      req.onerror = () => reject(req.error);
    });
    db.close();
    return val;
  } catch {
    return null;
  }
}

export function enqueueOutboxAction(action: Omit<OutboxAction, "id">): Promise<number> {
  const task = writeChain.then(async () => {
    const db = await openDB();
    const id = await new Promise<number>((resolve, reject) => {
      const tx = db.transaction(STORE_OUTBOX, "readwrite");
      const req = tx.objectStore(STORE_OUTBOX).add(action);
      req.onsuccess = () => resolve(Number(req.result));
      req.onerror = () => reject(tx.error);
    });
    db.close();
    return id;
  });
  writeChain = task.catch(() => undefined);
  return task;
}

export async function listOutboxActions(): Promise<OutboxAction[]> {
  await writeChain;
  const db = await openDB();
  const items = await new Promise<OutboxAction[]>((resolve, reject) => {
    const tx = db.transaction(STORE_OUTBOX, "readonly");
    const req = tx.objectStore(STORE_OUTBOX).getAll();
    req.onsuccess = () => resolve((req.result as OutboxAction[]) ?? []);
    req.onerror = () => reject(req.error);
  });
  db.close();
  return items.sort((a, b) => (a.id ?? 0) - (b.id ?? 0));
}

export async function deleteOutboxAction(id: number): Promise<void> {
  const db = await openDB();
  await new Promise<void>((resolve, reject) => {
    const tx = db.transaction(STORE_OUTBOX, "readwrite");
    tx.objectStore(STORE_OUTBOX).delete(id);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
  db.close();
}
