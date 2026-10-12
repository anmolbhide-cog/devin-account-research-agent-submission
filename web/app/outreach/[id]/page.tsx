import { OutreachDetailPage } from "@/components/focus/outreach-page";

export const metadata = { title: "Outreach" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <OutreachDetailPage id={decodeURIComponent(id)} />;
}
