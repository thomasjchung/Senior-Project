import client from "./client";
import type { MlResults } from "../types/ml";

export async function getMlResults(): Promise<MlResults> {
  const res = await client.get("/ml/results");
  return res.data;
}
