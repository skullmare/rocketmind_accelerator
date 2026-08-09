"use client";

/**
 * Личный баланс пользователя.
 *
 * Живёт в личном кабинете, а не в биллинге компании, потому что принадлежит
 * человеку, а не компании: на нём лежат остатки удалённых компаний, и он
 * переживает любую из них. В разделе «Биллинг» ему места нет — там счёт
 * конкретной компании.
 *
 * Работу агентов личный баланс не оплачивает: деньги сначала переводятся на
 * баланс компании. Компания-получатель выбирается явно — их у человека может
 * быть несколько, и молча пополнять «текущую» значит распоряжаться деньгами
 * за него. В списке только те компании, где он владелец или администратор:
 * пополнять чужой баланс участник не вправе.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRightLeft, Loader2, Wallet } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { api } from "@/lib/api";
import { useSession } from "@/lib/store";
import { cn, formatDateTime, formatRub } from "@/lib/utils";

export function PersonalBalanceCard() {
  const queryClient = useQueryClient();
  const companies = useSession((state) => state.companies);

  const personal = useQuery({ queryKey: ["personal-balance"], queryFn: api.billing.personal });

  const targets = companies.filter((item) => item.role === "owner" || item.role === "admin");
  const amountRub = personal.data?.amount_rub ?? 0;
  const entries = personal.data?.entries ?? [];

  const [amount, setAmount] = useState("");
  const [companyId, setCompanyId] = useState("");

  const transfer = useMutation({
    mutationFn: (value: number) => api.billing.transfer(companyId, value),
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: ["personal-balance"] });
      void queryClient.invalidateQueries({ queryKey: ["balance"] });
      setAmount("");
      toast.success(`${formatRub(result.amount_rub)} переведено на баланс компании`);
    },
    onError: (error: Error) => toast.error(error.message),
  });

  // Пустой блок с нулём объяснял бы сущность, с которой большинство никогда
  // не столкнётся: карточка появляется, только когда на балансе что-то есть
  // или когда там что-то было.
  if (amountRub <= 0 && entries.length === 0) return null;

  const value = Number(amount);
  const canSubmit =
    Number.isFinite(value) &&
    value > 0 &&
    value <= amountRub &&
    companyId !== "" &&
    !transfer.isPending;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Личный баланс</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="font-heading text-24 font-bold uppercase tracking-[-0.01em] text-foreground">
              {formatRub(amountRub)}
            </p>
            <p className="mt-1 max-w-md text-12 text-muted-foreground">
              Сюда попадают остатки удалённых компаний. Работу агентов личный баланс
              не оплачивает — переведите деньги на баланс компании.
            </p>
          </div>
          <Wallet className="h-4 w-4 shrink-0 text-muted-foreground" />
        </div>

        {amountRub > 0 ? (
          targets.length > 0 ? (
            <div className="flex flex-wrap items-end gap-2 border-t border-border pt-4">
              <div className="min-w-[140px]">
                <Label htmlFor="transfer-amount">Перевести, ₽</Label>
                <Input
                  id="transfer-amount"
                  type="number"
                  min="1"
                  max={amountRub}
                  step="100"
                  placeholder={String(amountRub)}
                  value={amount}
                  onChange={(event) => setAmount(event.target.value)}
                />
              </div>
              <div className="min-w-[200px] flex-1">
                <Label htmlFor="transfer-company">На баланс компании</Label>
                <Select
                  id="transfer-company"
                  value={companyId}
                  onValueChange={setCompanyId}
                  placeholder="Выберите компанию"
                  options={targets.map((item) => ({
                    value: item.company.id,
                    label: item.company.name,
                  }))}
                />
              </div>
              <Button disabled={!canSubmit} onClick={() => transfer.mutate(value)}>
                {transfer.isPending ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <ArrowRightLeft className="h-4 w-4" />
                )}
                Перевести
              </Button>
            </div>
          ) : (
            <p className="border-t border-border pt-4 text-14 text-muted-foreground">
              Переводить деньги можно только на баланс компании, где вы владелец или
              администратор. Создайте компанию — остаток перейдёт на её баланс.
            </p>
          )
        ) : null}

        {entries.length > 0 ? (
          <ul className="divide-y divide-border border-t border-border">
            {entries.map((entry) => (
              <li key={entry.id} className="flex items-center justify-between gap-3 py-2.5">
                <div className="min-w-0">
                  <p className="truncate text-14 text-foreground">{entry.description}</p>
                  <p className="text-12 text-muted-foreground">
                    {formatDateTime(entry.created_at)}
                  </p>
                </div>
                <span
                  className={cn(
                    "shrink-0 text-14 font-medium",
                    entry.amount_rub < 0 ? "text-muted-foreground" : "text-foreground",
                  )}
                >
                  {entry.amount_rub > 0 ? "+" : ""}
                  {formatRub(entry.amount_rub)}
                </span>
              </li>
            ))}
          </ul>
        ) : null}
      </CardContent>
    </Card>
  );
}
