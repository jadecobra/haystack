import { connection } from "next/server";
import { Suspense } from "react";
import { loadScreenSnapshot } from "../utils/screen-snapshot";
import { buildScreenModel } from "./screen-model";
import { ScreenView } from "./screen-view";

async function LoadedScreen() {
  const loaded = await loadScreenSnapshot();
  return (
    <ScreenView
      status="loaded"
      model={loaded ? buildScreenModel(loaded.raw, loaded.snap) : null}
    />
  );
}

export default async function ScreenPage() {
  await connection();
  return (
    <Suspense fallback={<ScreenView status="waiting" />}>
      <LoadedScreen />
    </Suspense>
  );
}
