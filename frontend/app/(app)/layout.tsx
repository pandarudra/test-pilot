import { Suspense } from "react";
import { ActiveSidebar, Sidebar } from "@/components/Sidebar";

export default function AppLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="text-[14px] lg:flex">
      <Suspense fallback={<Sidebar path={null} />}>
        <ActiveSidebar />
      </Suspense>
      <main className="min-w-0 flex-1 px-4 pt-8 pb-24 sm:px-8 lg:px-12 lg:pt-12">
        <div className="mx-auto max-w-[1120px]">{children}</div>
      </main>
    </div>
  );
}
