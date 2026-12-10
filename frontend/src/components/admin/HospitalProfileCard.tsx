import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Building2, Save, Upload } from "lucide-react";
import { toast } from "sonner";
import { Field, Panel, inputCls, textareaCls } from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api/client";
import {
  getHospitalProfile,
  hospitalKeys,
  updateHospitalProfile,
  uploadHospitalLogo,
  type HospitalProfile,
} from "@/lib/api/hospital";

/** LAB-15: the letterhead used by official documents and laboratory reports. */
export function HospitalProfileCard() {
  const queryClient = useQueryClient();
  const profile = useQuery({ queryKey: hospitalKeys.profile, queryFn: getHospitalProfile });
  const [form, setForm] = useState<Omit<HospitalProfile, "logo_configured">>({
    name: "",
    address: "",
    phone: "",
    email: "",
  });
  useEffect(() => {
    if (profile.data) {
      setForm({
        name: profile.data.name,
        address: profile.data.address,
        phone: profile.data.phone,
        email: profile.data.email,
      });
    }
  }, [profile.data]);
  const save = useMutation({
    mutationFn: () => updateHospitalProfile(form),
    onSuccess: (value) => {
      queryClient.setQueryData(hospitalKeys.profile, value);
      toast.success("Hospital profile saved");
    },
    onError: (error: unknown) => toast.error(errorMessage(error)),
  });
  const upload = useMutation({
    mutationFn: (file: File) => uploadHospitalLogo(file),
    onSuccess: (value) => {
      queryClient.setQueryData(hospitalKeys.profile, value);
      toast.success("Logo uploaded");
    },
    onError: (error: unknown) => toast.error(errorMessage(error)),
  });
  if (profile.isLoading) return <LoadingRows rows={3} />;
  if (profile.error)
    return <ErrorBlock error={profile.error} onRetry={() => void profile.refetch()} />;
  return (
    <Panel
      title={
        <span className="flex items-center gap-2">
          <Building2 className="h-4 w-4" /> Hospital profile & letterhead
        </span>
      }
    >
      <p className="mb-3 text-xs text-muted-foreground">
        These values appear on official laboratory reports. Leave a field blank to omit it. The logo
        is stored privately; JPEG and PNG are accepted and normalized for the PDF.
      </p>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Hospital name">
          <input
            className={inputCls}
            value={form.name}
            onChange={(event) => setForm({ ...form, name: event.target.value })}
          />
        </Field>
        <Field label="Phone">
          <input
            className={inputCls}
            value={form.phone}
            onChange={(event) => setForm({ ...form, phone: event.target.value })}
          />
        </Field>
        <Field label="Email">
          <input
            type="email"
            className={inputCls}
            value={form.email}
            onChange={(event) => setForm({ ...form, email: event.target.value })}
          />
        </Field>
        <Field label="Logo (JPEG or PNG)">
          <input
            type="file"
            accept="image/jpeg,image/png"
            className={inputCls}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) upload.mutate(file);
            }}
          />
        </Field>
      </div>
      <Field label="Address">
        <textarea
          className={textareaCls}
          rows={2}
          value={form.address}
          onChange={(event) => setForm({ ...form, address: event.target.value })}
        />
      </Field>
      <p className="mt-2 text-xs text-muted-foreground">
        Logo: {profile.data?.logo_configured ? "configured" : "not configured"}
      </p>
      <div className="mt-4 flex flex-wrap gap-2">
        <Button onClick={() => save.mutate()} disabled={save.isPending}>
          <Save /> {save.isPending ? "Saving…" : "Save hospital profile"}
        </Button>
        <Button
          variant="outline"
          onClick={() => document.querySelector<HTMLInputElement>('input[type="file"]')?.click()}
          disabled={upload.isPending}
        >
          <Upload /> {upload.isPending ? "Uploading…" : "Choose logo"}
        </Button>
      </div>
    </Panel>
  );
}
