import { CustomerDossierPage } from "@/components/pages/customer-dossier-page";

export async function generateMetadata({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  return { title: `Customer ${decodeURIComponent(slug)}` };
}

export default async function Page({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  return <CustomerDossierPage slug={decodeURIComponent(slug)} />;
}
