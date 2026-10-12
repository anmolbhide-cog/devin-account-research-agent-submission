import { NetworkHome } from "@/components/focus/network-home";

export const metadata = { title: "Your ways in" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <NetworkHome routeRep={decodeURIComponent(id)} />;
}
