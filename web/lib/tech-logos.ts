/**
 * Logo domains for the technologies Sumble reports, so a tech-stack chip can carry the tool's mark through the same
 * CompanyLogo path companies use (local file when fetched by `npm run logos`, else the favicon service, else a
 * letter). Keys are lowercase names as Sumble spells them; unknown tools fall back to a guess only when the name is
 * one plain word, otherwise no logo.
 */
const TECH_DOMAINS: Record<string, string> = {
  // source control
  "github": "github.com", "github enterprise": "github.com", "github actions": "github.com", "github copilot": "github.com",
  "gitlab": "gitlab.com", "bitbucket": "bitbucket.org", "azure devops": "azure.microsoft.com", "perforce": "perforce.com",
  "gerrit": "gerritcodereview.com", "subversion": "subversion.apache.org", "svn": "subversion.apache.org",
  // ai coding tools
  "cursor": "cursor.com", "claude code": "claude.ai", "claude": "claude.ai", "anthropic": "anthropic.com", "windsurf": "windsurf.com",
  "codeium": "codeium.com", "devin": "devin.ai", "copilot": "github.com", "openai": "openai.com", "chatgpt": "openai.com",
  "gemini": "gemini.google.com", "amazon q": "aws.amazon.com", "codewhisperer": "aws.amazon.com", "tabnine": "tabnine.com",
  "replit": "replit.com", "sourcegraph": "sourcegraph.com", "cody": "sourcegraph.com", "jetbrains ai": "jetbrains.com",
  // legacy and mainframe
  "informatica": "informatica.com", "mainframe": "ibm.com", "ibm db2": "ibm.com", "db2": "ibm.com", "cobol": "ibm.com", "cics": "ibm.com",
  "jcl": "ibm.com", "z/os": "ibm.com", "sas": "sas.com", "teradata": "teradata.com", "vb.net": "microsoft.com", "visual basic": "microsoft.com",
  "oracle": "oracle.com", "pl/sql": "oracle.com", "abap": "sap.com", "sap": "sap.com", "as400": "ibm.com", "rpg": "ibm.com",
  "powerbuilder": "appeon.com", "delphi": "embarcadero.com", "fortran": "fortran-lang.org", "tibco": "tibco.com", "mulesoft": "mulesoft.com",
  // ci/cd and devops
  "jenkins": "jenkins.io", "cloudbuild": "cloud.google.com", "cloud build": "cloud.google.com", "concourse": "concourse-ci.org",
  "circleci": "circleci.com", "travis ci": "travis-ci.com", "teamcity": "jetbrains.com", "bamboo": "atlassian.com", "argo cd": "argoproj.github.io",
  "argocd": "argoproj.github.io", "tekton": "tekton.dev", "spinnaker": "spinnaker.io", "harness": "harness.io", "octopus deploy": "octopus.com",
  "sonarqube": "sonarsource.com", "artifactory": "jfrog.com", "jfrog": "jfrog.com", "nexus": "sonatype.com", "gradle": "gradle.org", "maven": "maven.apache.org",
  // languages and frameworks
  "python": "python.org", "java": "java.com", "javascript": "developer.mozilla.org", "typescript": "typescriptlang.org", "matlab": "mathworks.com",
  "react": "react.dev", "angular": "angular.dev", "vue": "vuejs.org", "vue.js": "vuejs.org", "node.js": "nodejs.org", "node": "nodejs.org",
  "go": "go.dev", "golang": "go.dev", "rust": "rust-lang.org", "kotlin": "kotlinlang.org", "swift": "swift.org", "scala": "scala-lang.org",
  "c#": "dotnet.microsoft.com", ".net": "dotnet.microsoft.com", "c++": "isocpp.org", "ruby": "ruby-lang.org", "ruby on rails": "rubyonrails.org",
  "php": "php.net", "spring": "spring.io", "spring boot": "spring.io", "django": "djangoproject.com", "flask": "flask.palletsprojects.com",
  "next.js": "nextjs.org", "r": "r-project.org", "perl": "perl.org", "dart": "dart.dev", "flutter": "flutter.dev", "react native": "reactnative.dev",
  // cloud and infrastructure
  "gcp": "cloud.google.com", "google cloud": "cloud.google.com", "bigquery": "cloud.google.com", "aws": "aws.amazon.com", "azure": "azure.microsoft.com",
  "terraform": "terraform.io", "ansible": "ansible.com", "kubernetes": "kubernetes.io", "docker": "docker.com", "helm": "helm.sh", "openshift": "redhat.com",
  "vmware": "vmware.com", "snowflake": "snowflake.com", "databricks": "databricks.com", "spark": "spark.apache.org", "kafka": "kafka.apache.org",
  "airflow": "airflow.apache.org", "hadoop": "hadoop.apache.org", "redis": "redis.io", "postgresql": "postgresql.org", "postgres": "postgresql.org",
  "mysql": "mysql.com", "mongodb": "mongodb.com", "elasticsearch": "elastic.co", "datadog": "datadoghq.com", "splunk": "splunk.com",
  "new relic": "newrelic.com", "grafana": "grafana.com", "prometheus": "prometheus.io", "pagerduty": "pagerduty.com", "servicenow": "servicenow.com",
  "jira": "atlassian.com", "confluence": "atlassian.com", "salesforce": "salesforce.com", "okta": "okta.com", "cloudflare": "cloudflare.com",
  "linux": "kernel.org", "nginx": "nginx.org", "apache": "apache.org", "tableau": "tableau.com", "power bi": "powerbi.microsoft.com", "looker": "cloud.google.com",
  "pulumi": "pulumi.com", "chef": "chef.io", "puppet": "puppet.com", "vault": "vaultproject.io", "consul": "consul.io", "istio": "istio.io",
};

export function techDomain(name: string | null | undefined): string | null {
  const k = (name ?? "").trim().toLowerCase();
  if (!k) return null;
  const hit = TECH_DOMAINS[k] ?? TECH_DOMAINS[k.replace(/\s*\(.*$/, "")];
  if (hit) return hit;
  return /^[a-z][a-z0-9]{2,}$/.test(k) ? `${k}.com` : null;
}
