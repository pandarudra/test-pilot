import { Suspense, type ComponentType } from "react";
import { Loading } from "@/components/ui";

/** Server page wrapper: client views that read route params must render inside Suspense (cacheComponents). */
export function suspended(View: ComponentType) {
  return function Page() {
    return (
      <Suspense fallback={<Loading />}>
        <View />
      </Suspense>
    );
  };
}
