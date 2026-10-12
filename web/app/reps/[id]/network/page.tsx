import { NetworkPage } from "@/components/network/network-page";

export const metadata = { title: "My network" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <NetworkPage routeRep={decodeURIComponent(id)} />;
}
