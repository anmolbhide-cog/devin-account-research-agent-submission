import { Suspense } from "react";
import { AccountView } from "@/components/focus/plan-page";

export async function generateMetadata({ params }: { params: Promise<{ domain: string }> }) {
  const { domain } = await params;
  return { title: decodeURIComponent(domain) };
}

export default async function AccountPage({ params }: { params: Promise<{ domain: string }> }) {
  const { domain } = await params;
  return (
    <Suspense>
      <AccountView domain={decodeURIComponent(domain)} />
    </Suspense>
  );
}
