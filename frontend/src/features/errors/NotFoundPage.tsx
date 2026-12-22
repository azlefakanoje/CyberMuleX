import { Link } from "react-router-dom";
import { PageHeader } from "../../components/layout/PageHeader";
import { EmptyState } from "../../components/ui/EmptyState";

export function NotFoundPage() {
  return (
    <>
      {/* Every page has a top-level heading, so screen-reader users know where they landed. */}
      <PageHeader eyebrow="Error 404" title="Page not found" />
      <EmptyState
        title="This page does not exist"
        description="The address may be mistyped, or the page may have moved. Use the navigation or go back to the start page."
        action={<Link className="btn btn--secondary" to="/">Go to start page</Link>}
      />
    </>
  );
}
