"use client";

/** Карточка созданного документа: показ и скачивание по временной ссылке. */

import { Download, FileText } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import type { Artifact } from "@/lib/types";
import { formatBytes } from "@/lib/utils";

export function ArtifactCard({ artifact }: { artifact: Artifact }) {
  const [loading, setLoading] = useState(false);

  // Ссылка из события живёт минуты; для скачивания всегда берём свежую.
  const download = async () => {
    setLoading(true);
    try {
      const { url } = await api.files.downloadUrl(artifact.artifact_id);
      window.open(url, "_blank", "noopener,noreferrer");
    } catch {
      if (artifact.download_url) {
        window.open(artifact.download_url, "_blank", "noopener,noreferrer");
      }
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex items-center gap-3 rounded-xl border border-ink-200 bg-white p-3 dark:border-ink-800 dark:bg-ink-900">
      <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-brand-100 text-brand-800 dark:bg-brand-900/40 dark:text-brand-200">
        <FileText className="h-5 w-5" />
      </div>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium text-ink-900 dark:text-white">
          {artifact.title}
        </p>
        <p className="text-xs uppercase text-ink-400">
          {artifact.kind}
          {artifact.size_bytes ? ` · ${formatBytes(artifact.size_bytes)}` : ""}
        </p>
      </div>
      <Button size="sm" variant="outline" onClick={download} disabled={loading}>
        <Download className="h-3.5 w-3.5" />
        Скачать
      </Button>
    </div>
  );
}
