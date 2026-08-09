"use client";

/**
 * Экран пользователя без компаний.
 *
 * Такое состояние законно: человек удалил единственную компанию и остался
 * с аккаунтом, личным балансом и историей. Показывать ему пустые «Проекты»,
 * «Компанию» и «Биллинг» нечестно — этих сущностей у него сейчас нет.
 * Поэтому вместо разделов остаётся одно действие: создать компанию.
 */

import { Building2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { CreateCompanyDialog } from "@/components/company/create-company-dialog";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";

export function NoCompanyScreen() {
  const router = useRouter();
  const [open, setOpen] = useState(false);

  return (
    <div className="mx-auto max-w-2xl px-4 py-10 sm:px-6 sm:py-12">
      <Card>
        <EmptyState
          icon={Building2}
          title="У вас пока нет компании"
          description="Проекты, команда агентов и баланс живут внутри компании. Создайте её — и Alex возьмётся за первую задачу."
          action={
            <Button size="lg" onClick={() => setOpen(true)}>
              Создать компанию
            </Button>
          }
        />
      </Card>

      <CreateCompanyDialog
        open={open}
        onOpenChange={setOpen}
        onCreated={() => router.push("/dashboard")}
      />
    </div>
  );
}
