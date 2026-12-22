import { Link } from "react-router-dom";
import { EmptyState } from "../../components/ui/EmptyState";

export function NotFoundPage() {
  return (
    <EmptyState
      title="Page not found"
      description="The page you requested does not exist in the investigation console."
      action={<Link className="btn btn--secondary" to="/">Go to start page</Link>}
    />
  );
}
