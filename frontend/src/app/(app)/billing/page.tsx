"use client";

/**
 * Биллинг компании.
 *
 * Тарифов нет: у компании есть рублёвый баланс, и стоимость каждого вызова
 * модели списывается с него сразу. Поэтому раздел устроен как выписка по
 * счёту — видно, какая модель вызывалась, по какой цене за 1M токенов,
 * сколько токенов ушло на вход и на выход и во сколько это обошлось
 * в рублях. Ничего не агрегируется «до понятного» — пользователь должен
 * иметь возможность проверить счёт до последнего вызова.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDownCircle, ArrowUpCircle, Loader2, Wallet } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input, Label } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { useCurrentCompany } from "@/lib/store";
import type { PaymentStatus } from "@/lib/types";
import { cn, formatDateTime, formatRub, formatTokens } from "@/lib/utils";

const PAGE_SIZE = 25;
const TOPUP_PRESETS = [1000, 3000, 10000];

const PAYMENT_LABELS: Record<PaymentStatus, string> = {
  pending: "ожидает оплаты",
  waiting_for_capture: "подтверждается",
  succeeded: "зачислен",
  canceled: "отменён",
};

export default function BillingPage() {
  return (
    <Suspense fallback={<Skeleton className="m-8 h-64" />}>
      <BillingContent />
    </Suspense>
  );
}

function BillingContent() {
  const queryClient = useQueryClient();
  const searchParams = useSearchParams();
  const current = useCurrentCompany();
  const companyId = current?.company.id;
  const canTopUp = current?.role === "owner" || current?.role === "admin";

  const [page, setPage] = useState(0);
  const [amount, setAmount] = useState("3000");

  const balance = useQuery({
    queryKey: ["balance", companyId],
    queryFn: () => api.billing.balance(companyId!),
    enabled: Boolean(companyId),
  });

  const summary = useQuery({
    queryKey: ["billing-summary", companyId],
    queryFn: () => api.billing.summary(companyId!),
    enabled: Boolean(companyId),
  });

  const usage = useQuery({
    queryKey: ["billing-usage", companyId, page],
    queryFn: () => api.billing.usage(companyId!, { limit: PAGE_SIZE, offset: page * PAGE_SIZE }),
    enabled: Boolean(companyId),
  });

  const byModel = useQuery({
    queryKey: ["billing-breakdown", companyId, "model"],
    queryFn: () => api.billing.breakdown(companyId!, "model"),
    enabled: Boolean(companyId),
  });

  const payments = useQuery({
    queryKey: ["payments", companyId],
    queryFn: () => api.billing.payments(companyId!),
    enabled: Boolean(companyId),
  });

  const refreshBilling = () => {
    void queryClient.invalidateQueries({ queryKey: ["balance", companyId] });
    void queryClient.invalidateQueries({ queryKey: ["payments", companyId] });
  };

  const topUp = useMutation({
    mutationFn: () => api.billing.topUp(companyId!, Number(amount)),
    onSuccess: (payment) => {
      refreshBilling();
      if (payment.confirmation_url) {
        // Оплата проходит на стороне ЮKassa — уводим пользователя туда.
        window.location.href = payment.confirmation_url;
        return;
      }
      toast.error("Платёжный сервис не вернул ссылку на оплату");
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const refreshPayment = useMutation({
    mutationFn: (paymentId: string) => api.billing.refreshPayment(companyId!, paymentId),
    onSuccess: (payment) => {
      refreshBilling();
      if (payment.credited_at) toast.success("Платёж зачислен на баланс");
    },
    onError: (error: Error) => toast.error(error.message),
  });

  // Возврат со страницы оплаты: уведомление провайдера может ещё не дойти,
  // поэтому состояние незачисленных платежей перечитываем сами.
  const returnedFromPayment = searchParams.get("paid") !== null;
  const pendingPayments = payments.data?.filter((payment) => !payment.credited_at) ?? [];
  const pendingIds = pendingPayments.map((payment) => payment.id).join(",");

  useEffect(() => {
    if (!returnedFromPayment || !companyId || !pendingIds) return;
    for (const paymentId of pendingIds.split(",")) {
      void api.billing
        .refreshPayment(companyId, paymentId)
        .then(() => refreshBilling())
        .catch(() => undefined);
    }
    // Перечитываем один раз на возврат: дальше состояние обновит уведомление.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [returnedFromPayment, companyId, pendingIds]);

  const amountValue = Number(amount);
  const amountIsValid = Number.isFinite(amountValue) && amountValue >= 100;

  return (
    <div className="mx-auto max-w-5xl space-y-6 px-6 py-8">
      <div>
        <h1 className="h3 text-foreground">Биллинг</h1>
        <p className="mt-2 text-14 text-muted-foreground">
          Баланс закреплён за компанией «{current?.company.name}». Стоимость каждого
          вызова модели списывается с него сразу после ответа.
        </p>
      </div>

      {/* Баланс и пополнение */}
      <div className="grid gap-4 lg:grid-cols-[1fr_1.2fr]">
        <Card>
          <CardContent className="py-5">
            <div className="flex items-center justify-between">
              <span className="font-mono text-12 uppercase tracking-[0.08em] text-muted-foreground">
                Баланс компании
              </span>
              <Wallet className="h-4 w-4 text-muted-foreground" />
            </div>
            {balance.isLoading ? (
              <Skeleton className="mt-3 h-10" />
            ) : (
              <>
                <p
                  className={cn(
                    "mt-2 font-heading text-32 font-bold uppercase tracking-[-0.01em]",
                    (balance.data?.amount_rub ?? 0) > 0 ? "text-foreground" : "text-destructive",
                  )}
                >
                  {formatRub(balance.data?.amount_rub ?? 0)}
                </p>
                <p className="mt-1 text-12 text-muted-foreground">
                  Пополнено {formatRub(balance.data?.total_topped_up_rub ?? 0)} · Потрачено{" "}
                  {formatRub(balance.data?.total_spent_rub ?? 0)}
                </p>
                <p className="mt-2 text-12 text-muted-foreground">
                  Курс расчёта: 1 $ = {balance.data?.usd_rub_rate ?? 0} ₽
                </p>
                {(balance.data?.amount_rub ?? 0) <= 0 ? (
                  <p className="mt-3 text-12 text-destructive">
                    Баланс исчерпан — новые запросы к Alex не запустятся, пока вы не
                    пополните счёт.
                  </p>
                ) : null}
              </>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Пополнить баланс</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            {canTopUp ? (
              <>
                <div className="flex flex-wrap gap-2">
                  {TOPUP_PRESETS.map((preset) => (
                    <Button
                      key={preset}
                      size="sm"
                      variant={String(preset) === amount ? "outline" : "ghost"}
                      onClick={() => setAmount(String(preset))}
                    >
                      {formatRub(preset)}
                    </Button>
                  ))}
                </div>
                <div>
                  <Label htmlFor="topup-amount">Сумма, ₽</Label>
                  <Input
                    id="topup-amount"
                    type="number"
                    min="100"
                    step="100"
                    value={amount}
                    onChange={(event) => setAmount(event.target.value)}
                  />
                  <p className="mt-1.5 text-12 text-muted-foreground">
                    Минимум 100 ₽. Оплата проходит на защищённой странице ЮKassa,
                    реквизиты карты платформе не передаются.
                  </p>
                </div>
                <Button
                  onClick={() => topUp.mutate()}
                  disabled={!amountIsValid || topUp.isPending}
                >
                  {topUp.isPending ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <ArrowUpCircle className="h-4 w-4" />
                  )}
                  Пополнить через ЮKassa
                </Button>
              </>
            ) : (
              <p className="text-14 text-muted-foreground">
                Пополнять баланс могут владелец и администраторы компании.
              </p>
            )}
          </CardContent>
        </Card>
      </div>

      {/* Свод за 30 дней */}
      {summary.data ? (
        <div className="grid gap-4 sm:grid-cols-4">
          <Stat label="Вызовов моделей" value={String(summary.data.calls)} />
          <Stat label="Токенов на вход" value={formatTokens(summary.data.input_tokens)} />
          <Stat label="Токенов на выход" value={formatTokens(summary.data.output_tokens)} />
          <Stat label="Расход за 30 дней" value={formatRub(summary.data.cost_rub)} />
        </div>
      ) : null}

      {/* Журнал вызовов */}
      <Card>
        <CardHeader>
          <CardTitle>Журнал вызовов</CardTitle>
        </CardHeader>
        <CardContent>
          {usage.isLoading ? (
            <Skeleton className="h-40" />
          ) : (usage.data?.items ?? []).length === 0 ? (
            <p className="py-10 text-center text-14 text-muted-foreground">
              Расходов пока нет: ни один агент ещё не обращался к модели.
            </p>
          ) : (
            <>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[820px] text-14">
                  <thead>
                    <tr className="border-b border-border text-left font-mono text-12 uppercase tracking-[0.08em] text-muted-foreground">
                      <th className="py-2 pr-3 font-normal">Когда</th>
                      <th className="py-2 pr-3 font-normal">Модель</th>
                      <th className="py-2 pr-3 font-normal">Агент</th>
                      <th className="py-2 pr-3 text-right font-normal">Цена за 1M (вх/вых)</th>
                      <th className="py-2 pr-3 text-right font-normal">Токены вх</th>
                      <th className="py-2 pr-3 text-right font-normal">Токены вых</th>
                      <th className="py-2 text-right font-normal">Стоимость</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {(usage.data?.items ?? []).map((record) => (
                      <tr key={record.id}>
                        <td className="whitespace-nowrap py-2.5 pr-3 text-muted-foreground">
                          {formatDateTime(record.created_at)}
                        </td>
                        <td className="py-2.5 pr-3 font-caption text-12">
                          {record.resource_key}
                        </td>
                        <td className="py-2.5 pr-3 text-muted-foreground">
                          {record.agent_key ?? "—"}
                        </td>
                        <td className="whitespace-nowrap py-2.5 pr-3 text-right text-muted-foreground">
                          ${record.input_price_per_1m.toFixed(2)} / $
                          {record.output_price_per_1m.toFixed(2)}
                        </td>
                        <td className="py-2.5 pr-3 text-right">
                          {formatTokens(record.input_tokens)}
                        </td>
                        <td className="py-2.5 pr-3 text-right">
                          {formatTokens(record.output_tokens)}
                        </td>
                        <td className="whitespace-nowrap py-2.5 text-right font-medium">
                          {formatRub(record.cost_rub)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="mt-4 flex items-center justify-between border-t border-border pt-4">
                <span className="text-12 text-muted-foreground">
                  Показано {page * PAGE_SIZE + (usage.data?.items.length ?? 0)} из{" "}
                  {usage.data?.total ?? 0}
                </span>
                <div className="flex gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={page === 0}
                    onClick={() => setPage((value) => Math.max(value - 1, 0))}
                  >
                    Назад
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={!usage.data?.has_more}
                    onClick={() => setPage((value) => value + 1)}
                  >
                    Дальше
                  </Button>
                </div>
              </div>
            </>
          )}
        </CardContent>
      </Card>

      {/* Расходы по моделям */}
      <Card>
        <CardHeader>
          <CardTitle>Расходы по моделям за 30 дней</CardTitle>
        </CardHeader>
        <CardContent>
          {byModel.isLoading ? (
            <Skeleton className="h-20" />
          ) : (byModel.data ?? []).length === 0 ? (
            <p className="text-14 text-muted-foreground">Расходов пока нет.</p>
          ) : (
            <ul className="divide-y divide-border">
              {(byModel.data ?? []).map((row) => (
                <li key={row.key} className="flex items-center justify-between gap-3 py-2.5">
                  <div className="min-w-0">
                    <p className="truncate font-caption text-12 text-foreground">{row.key}</p>
                    <p className="text-12 text-muted-foreground">
                      {row.calls} вызовов · {formatTokens(row.input_tokens)} вх /{" "}
                      {formatTokens(row.output_tokens)} вых
                    </p>
                  </div>
                  <span className="shrink-0 text-14 font-medium">{formatRub(row.cost_rub)}</span>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      {/* Пополнения */}
      <Card>
        <CardHeader>
          <CardTitle>История пополнений</CardTitle>
        </CardHeader>
        <CardContent>
          {payments.isLoading ? (
            <Skeleton className="h-20" />
          ) : (payments.data ?? []).length === 0 ? (
            <p className="text-14 text-muted-foreground">Пополнений пока не было.</p>
          ) : (
            <ul className="divide-y divide-border">
              {(payments.data ?? []).map((payment) => (
                <li key={payment.id} className="flex items-center justify-between gap-3 py-3">
                  <div className="flex min-w-0 items-center gap-2.5">
                    <ArrowDownCircle className="h-4 w-4 shrink-0 text-muted-foreground" />
                    <div className="min-w-0">
                      <p className="text-14 text-foreground">{formatRub(payment.amount_rub)}</p>
                      <p className="text-12 text-muted-foreground">
                        {formatDateTime(payment.created_at)}
                      </p>
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <Badge
                      variant={payment.credited_at ? "green-subtle" : "neutral"}
                      size="sm"
                    >
                      {PAYMENT_LABELS[payment.status] ?? payment.status}
                    </Badge>
                    {!payment.credited_at && payment.confirmation_url ? (
                      <>
                        <a
                          className="text-12 underline underline-offset-4"
                          href={payment.confirmation_url}
                        >
                          оплатить
                        </a>
                        <Button
                          size="xs"
                          variant="ghost"
                          disabled={refreshPayment.isPending}
                          onClick={() => refreshPayment.mutate(payment.id)}
                        >
                          Проверить
                        </Button>
                      </>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <Card>
      <CardContent className="py-4">
        <span className="font-mono text-12 uppercase tracking-[0.08em] text-muted-foreground">
          {label}
        </span>
        <p className="mt-2 font-heading text-24 font-bold uppercase tracking-[-0.01em] text-foreground">
          {value}
        </p>
      </CardContent>
    </Card>
  );
}
