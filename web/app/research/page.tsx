import { Suspense } from "react";
import { AccountsPage } from "@/components/pages/accounts-page";

export const metadata = { title: "All research runs" };

/* The old accounts table and run form, kept under More. */
export default function ResearchPage() {
  return (
    <Suspense>
      <AccountsPage />
    </Suspense>
  );
}
