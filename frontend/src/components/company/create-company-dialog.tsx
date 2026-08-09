"use client";

/**
 * Создание компании.
 *
 * Компания — корень всего рабочего пространства: у неё свой баланс, свои
 * проекты и свой контекст для агентов. Поэтому создание живёт в модальном
 * окне, а не в строке ввода внутри меню: это отдельное решение пользователя,
 * а не пункт списка.
 *
 * Окно используется в двух местах — в переключателе компаний и на экране
 * пользователя без компаний, — и оба ведут себя одинаково.
 */

import { useMutation } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input, Label } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { api } from "@/lib/api";
import { INDUSTRY_OPTIONS, STAGE_OPTIONS } from "@/lib/company-options";
import { useSession } from "@/lib/store";

export function CreateCompanyDialog({
  open,
  onOpenChange,
  onCreated,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated?: (companyId: string) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        {/* Содержимое размонтируется вместе с закрытием окна, поэтому форма
            каждый раз открывается чистой — сбрасывать её вручную не нужно. */}
        <CreateCompanyForm onClose={() => onOpenChange(false)} onCreated={onCreated} />
      </DialogContent>
    </Dialog>
  );
}

function CreateCompanyForm({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated?: (companyId: string) => void;
}) {
  const setCompanies = useSession((state) => state.setCompanies);
  const setCurrentCompany = useSession((state) => state.setCurrentCompany);
  const [form, setForm] = useState({ name: "", industry: "", stage: "" });

  const create = useMutation({
    mutationFn: () =>
      api.companies.create({
        name: form.name.trim(),
        industry: form.industry || undefined,
        stage: form.stage || undefined,
      }),
    onSuccess: async (company) => {
      // Список компаний перечитывается с сервера: он же приносит роль
      // пользователя в новой компании.
      setCompanies(await api.companies.list());
      setCurrentCompany(company.id);
      toast.success(`Компания «${company.name}» создана`);
      onClose();
      onCreated?.(company.id);
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const canSubmit = form.name.trim().length > 0 && !create.isPending;

  return (
    <>
      <DialogHeader>
        <DialogTitle>Новая компания</DialogTitle>
        <DialogDescription>
          У каждой компании свой баланс, свои проекты и свой контекст, с которым
          работают агенты.
        </DialogDescription>
      </DialogHeader>

      <div className="space-y-4">
        <div>
          <Label htmlFor="new-company-name">Название *</Label>
          <Input
            id="new-company-name"
            autoFocus
            placeholder="ООО «Ромашка»"
            value={form.name}
            onChange={(event) => setForm({ ...form, name: event.target.value })}
            onKeyDown={(event) => {
              if (event.key === "Enter" && canSubmit) create.mutate();
            }}
          />
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <Label htmlFor="new-company-industry">Отрасль</Label>
            <Select
              id="new-company-industry"
              value={form.industry}
              onValueChange={(industry) => setForm({ ...form, industry })}
              options={INDUSTRY_OPTIONS}
              emptyOption="Не указана"
              placeholder="Не указана"
            />
          </div>
          <div>
            <Label htmlFor="new-company-stage">Стадия бизнеса</Label>
            <Select
              id="new-company-stage"
              value={form.stage}
              onValueChange={(stage) => setForm({ ...form, stage })}
              options={STAGE_OPTIONS}
              emptyOption="Не указана"
              placeholder="Не указана"
            />
          </div>
        </div>
      </div>

      <DialogFooter>
        <Button variant="ghost" onClick={onClose}>
          Отмена
        </Button>
        <Button disabled={!canSubmit} onClick={() => create.mutate()}>
          {create.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
          Создать компанию
        </Button>
      </DialogFooter>
    </>
  );
}
