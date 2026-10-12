import { Suspense } from "react";
import { OnboardingFlow } from "./onboarding-flow";

export const metadata = { title: "Set up your profile" };

export default function OnboardingPage() {
  return (
    <Suspense>
      <OnboardingFlow />
    </Suspense>
  );
}
