"use client";

/**
 * Балансы пользователей: просмотр и пополнение.
 *
 * Деньги зачисляются на личный баланс — тот самый, куда попадают остатки
 * удалённых компаний. Оттуда пользователь переводит их на баланс своей
 * компании: работу агентов оплачивает компания, а не человек, поэтому
 * ручное пополнение не пытается угадать, какой из компаний нужны деньги.
 *
 * Каждое пополнение попадает в неизменяемый журнал движений и в аудит.
 */

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Loader2, Wallet } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input, Label } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { AdminUser } from "@/lib/types";
import { formatDateTime, formatRub } from "@/lib/utils";

const PAGE_SIZE = 25;

export default function AdminBalancesPage() {
  const queryClient = useQueryClient();
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState<AdminUser | null>(null);
  const [amount, setAmount] = useState("");
  const [comment, setComment] = useState("");

  const users = useQuery({
    queryKey: ["admin-users", query, page],
    queryFn: () =>
      api.admin.users({ query: query || undefined, limit: PAGE_SIZE, offset: page * PAGE_SIZE }),
    placeholderData: keepPreviousData,
  });

  const balance = useQuery({
    queryKey: ["admin-user-balance", selected?.id],
    queryFn: () => api.admin.userBalance(selected!.id),
    enabled: Boolean(selected),
  });

  const topUp = useMutation({
    mutationFn: () =>
      api.admin.topUpUserBalance(selected!.id, Number(amount.replace(",", ".")), comment.trim()),
    onSuccess: (result) => {
      toast.success(`Баланс пополнен, остаток ${formatRub(result.amount_rub)}`);
      setAmount("");
      setComment("");
      void queryClient.invalidateQueries({ queryKey: ["admin-user-balance", selected?.id] });
      void queryClient.invalidateQueries({ queryKey: ["admin-users"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const parsed = Number(amount.replace(",", "."));
  const amountValid = Number.isFinite(parsed) && parsed > 0;
  const total = users.data?.total ?? 0;

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <CardTitle>Балансы пользователей</CardTitle>
          <Input
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setPage(0);
            }}
            placeholder="Поиск по email или имени"
            className="sm:max-w-xs"
          />
        </CardHeader>

        <CardContent>
          {users.isLoading ? (
            <Skeleton className="h-40" />
          ) : (users.data?.items.length ?? 0) === 0 ? (
            <p className="py-10 text-center text-14 text-muted-foreground">
              {query ? "По этому запросу никого нет." : "Пользователей пока нет."}
            </p>
          ) : (
            <ul className="divide-y divide-border">
              {users.data?.items.map((user) => (
                <li key={user.id} className="flex items-center justify-between gap-3 py-3">
                  <div className="min-w-0">
                    <p className="truncate text-14 font-medium text-foreground">
                      {user.full_name ?? user.email}
                    </p>
                    <p className="truncate text-12 text-muted-foreground">{user.email}</p>
                  </div>
                  <div className="flex shrink-0 items-center gap-3">
                    <span className="font-caption text-14 text-foreground">
                      {formatRub(user.balance_rub)}
                    </span>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        setSelected(user);
                        setAmount("");
                        setComment("");
                      }}
                    >
                      <Wallet className="h-3.5 w-3.5" />
                      Баланс
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          )}

          {total > PAGE_SIZE ? (
            <div className="mt-4 flex items-center justify-between border-t border-border pt-4">
              <span className="text-12 text-muted-foreground">
                {page * PAGE_SIZE + 1}–{Math.min((page + 1) * PAGE_SIZE, total)} из {total}
              </span>
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={page === 0 || users.isFetching}
                  onClick={() => setPage((value) => Math.max(value - 1, 0))}
                >
                  Назад
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={!users.data?.has_more || users.isFetching}
                  onClick={() => setPage((value) => value + 1)}
                >
                  Вперёд
                </Button>
              </div>
            </div>
          ) : null}
        </CardContent>
      </Card>

      <Dialog open={selected !== null} onOpenChange={(open) => !open && setSelected(null)}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>Баланс пользователя</DialogTitle>
            <DialogDescription>
              {selected?.email}. Деньги зачисляются на личный баланс, откуда пользователь
              переводит их на баланс своей компании.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-4">
            <div className="rounded-sm border border-border bg-rm-gray-1 px-4 py-3">
              <p className="font-mono text-12 uppercase tracking-[0.08em] text-muted-foreground">
                Остаток
              </p>
              <p className="mt-1 font-heading text-24 font-bold uppercase text-foreground">
                {balance.isLoading ? "…" : formatRub(balance.data?.amount_rub ?? 0)}
              </p>
            </div>

            <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
              <div className="sm:w-40">
                <Label htmlFor="topup-amount">Сумма, ₽</Label>
                <Input
                  id="topup-amount"
                  inputMode="decimal"
                  value={amount}
                  placeholder="1000"
                  onChange={(event) => setAmount(event.target.value)}
                />
              </div>
              <div className="min-w-0 flex-1">
                <Label htmlFor="topup-comment">Основание</Label>
                <Input
                  id="topup-comment"
                  value={comment}
                  placeholder="Компенсация, промо, договор №…"
                  onChange={(event) => setComment(event.target.value)}
                />
              </div>
              <Button
                className="sm:shrink-0"
                disabled={!amountValid || topUp.isPending}
                onClick={() => topUp.mutate()}
              >
                {topUp.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
                Пополнить
              </Button>
            </div>

            <div>
              <Label>Движения</Label>
              {balance.isLoading ? (
                <Skeleton className="h-24" />
              ) : (balance.data?.entries.length ?? 0) === 0 ? (
                <p className="py-6 text-center text-14 text-muted-foreground">
                  Движений по балансу пока не было.
                </p>
              ) : (
                <ul className="max-h-[40vh] divide-y divide-border overflow-y-auto pr-1">
                  {balance.data?.entries.map((entry) => (
                    <li key={entry.id} className="flex items-center justify-between gap-3 py-2">
                      <div className="min-w-0">
                        <p className="truncate text-14 text-foreground">
                          {entry.description || entry.kind}
                        </p>
                        <p className="text-12 text-muted-foreground">
                          {formatDateTime(entry.created_at)}
                        </p>
                      </div>
                      <span className="shrink-0 font-caption text-14 text-foreground">
                        {entry.amount_rub > 0 ? "+" : ""}
                        {formatRub(entry.amount_rub)}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>

          <DialogFooter>
            <Button variant="ghost" onClick={() => setSelected(null)}>
              Закрыть
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
