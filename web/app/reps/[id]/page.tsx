import { RepPage } from "@/components/pages/rep-page";

export const metadata = { title: "Your voice and learning" };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <RepPage repId={decodeURIComponent(id)} />;
}
