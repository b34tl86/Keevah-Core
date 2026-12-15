// The organisation's sign-in link in Settings → Branding: read-only and selectable, with Copy link. With no usable
// short name there is no link, only the reason.
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";

const NO_SHORT_NAME = "This organisation's short name can't be used in a link. A super admin can change it.";

/** The address to show: the server's (from PUBLIC_BASE_URL) when it has one, else this browser's origin and the path. */
const signinLink = (path: string | null, url: string | null): string | null =>
  path === null ? null : (url ?? `${window.location.origin}${path}`);

export function SigninLink({ path, url }: { path: string | null; url: string | null }) {
  const link = signinLink(path, url);
  if (link === null) return <p className="text-sm text-muted-foreground">{NO_SHORT_NAME}</p>;
  const copy = async () => {
    try {
      if (!navigator.clipboard) throw new Error("Clipboard unavailable");
      await navigator.clipboard.writeText(link);
      toast.success("Link copied.");
    } catch {
      toast.error("Couldn't copy. Select it and copy it yourself.");
    }
  };
  return (
    <Field className="[&>*]:max-w-xl">
      <FieldLabel htmlFor="brand-signin-link">Sign-in link</FieldLabel>
      <div className="flex flex-wrap items-center gap-2">
        <Input
          id="brand-signin-link"
          readOnly
          value={link}
          onFocus={(e) => e.currentTarget.select()}
          spellCheck={false}
          className="min-h-11 min-w-0 flex-1 font-mono sm:min-h-0"
        />
        <Button type="button" variant="outline" className="min-h-11 sm:min-h-0" onClick={() => void copy()}>
          Copy link
        </Button>
      </div>
    </Field>
  );
}
