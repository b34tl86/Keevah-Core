// A template's Danger zone, at the foot of its page for those who may change it: delete it for good, once its name is typed.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { ConfirmByName, DangerRow, DangerZoneCard } from "@/components/common/danger-zone";
import { Button } from "@/components/ui/button";
import { scheduleKeys } from "./schedules/api";
import { deleteTemplate, templateKeys, type ReportTemplate } from "./templates";

export function DeleteTemplate({ template, tenantId }: { template: ReportTemplate; tenantId: number | null }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const shared = template.shared_with.length > 0;

  const remove = useMutation({
    mutationFn: () => deleteTemplate(template.id, tenantId),
    meta: { handlesErrors: true },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: templateKeys.all });
      void queryClient.invalidateQueries({ queryKey: scheduleKeys.all }); // its scheduled emails are deleted with it
      void navigate("/reports");
      toast.success(`Deleted ${template.name}`);
    },
  });

  return (
    <DangerZoneCard>
      <DangerRow
        title="Delete template"
        action={
          <ConfirmByName
            open={open}
            onOpenChange={(next) => {
              if (next) remove.reset();
              setOpen(next);
            }}
            trigger={<Button variant="destructive">Delete template…</Button>}
            title={`Delete ${template.name}`}
            consequence="This template is deleted for everyone it's shared with, and can't be brought back."
            notes={shared ? ["Clone it first if you want to keep a copy."] : []}
            nameLabel="Type the template's name to confirm"
            confirmLabel="Delete template"
            name={template.name}
            pending={remove.isPending}
            error={remove.error}
            onConfirm={() => remove.mutate()}
            onEdit={() => remove.reset()}
            onCloseAutoFocus={(event) => {
              if (remove.isSuccess) event.preventDefault(); // deleted: the page has moved on
            }}
          />
        }
      >
        <p className="max-w-[65ch] text-muted-foreground">
          Deletes it for everyone it's shared with. Files already downloaded stay as they are. This can't be undone.
        </p>
      </DangerRow>
    </DangerZoneCard>
  );
}
