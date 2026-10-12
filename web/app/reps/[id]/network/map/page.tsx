import { redirect } from "next/navigation";

/* The map is My network's main view again; old /network/map links land there. */
export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  redirect(`/reps/${encodeURIComponent(decodeURIComponent(id))}/network`);
}
