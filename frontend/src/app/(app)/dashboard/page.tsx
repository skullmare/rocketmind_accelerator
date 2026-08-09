"use client";

/** Дашборд: проекты компании, её баланс и расход за месяц. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LayoutGrid, MessageSquare, Plus, Wallet } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { useCurrentCompany } from "@/lib/store";
import { cn, formatRelative, formatRub } from "@/lib/utils";

export default function DashboardPage() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const current = useCurrentCompany();
  const companyId = current?.company.id;

  const projects = useQuery({
    queryKey: ["projects", companyId],
    queryFn: () => api.projects.list(companyId!),
    enabled: Boolean(companyId),
  });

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

  const createProject = useMutation({
    mutationFn: () => api.projects.create(companyId!, { name: "Новый проект" }),
    onSuccess: (project) => {
      void queryClient.invalidateQueries({ queryKey: ["projects"] });
      router.push(`/projects/${project.id}`);
    },
    onError: (error: Error) => toast.error(error.message),
  });

  return (
    <div className="mx-auto max-w-5xl px-6 py-8">
      <div className="mb-8 flex items-end justify-between">
        <div>
          <h1 className="h3 text-foreground">{current?.company.name}</h1>
          <p className="mt-2 text-14 text-muted-foreground">
            Каждый проект — отдельный рабочий диалог с Alex и его командой.
          </p>
        </div>
        <Button onClick={() => createProject.mutate()} disabled={createProject.isPending}>
          <Plus className="h-4 w-4" />
          Новый проект
        </Button>
      </div>

      {/* Баланс и расход: тарифов нет, работу ограничивает только баланс */}
      {balance.data ? (
        <div className="mb-8 grid gap-4 sm:grid-cols-3">
          <StatCard
            label="Баланс компании"
            value={formatRub(balance.data.amount_rub)}
            hint={
              balance.data.amount_rub > 0
                ? "списывается за каждый вызов модели"
                : "пополните баланс, чтобы продолжить работу"
            }
            icon={<Wallet className="h-4 w-4 text-muted-foreground" />}
            alarming={balance.data.amount_rub <= 0}
          />
          <StatCard
            label="Расход за 30 дней"
            value={formatRub(summary.data?.cost_rub ?? 0)}
            hint={`${summary.data?.calls ?? 0} вызовов моделей`}
          />
          <StatCard
            label="Запусков за 30 дней"
            value={String(summary.data?.runs ?? 0)}
            hint={`${projects.data?.length ?? 0} активных проектов`}
          />
        </div>
      ) : null}

      {balance.data && balance.data.amount_rub <= 0 ? (
        <Card className="mb-8">
          <CardContent className="flex flex-wrap items-center justify-between gap-3 py-4">
            <p className="text-14 text-foreground">
              Баланс исчерпан: Alex не сможет взять новую задачу, пока вы не пополните счёт.
            </p>
            <Link href="/billing">
              <Button size="sm">Пополнить баланс</Button>
            </Link>
          </CardContent>
        </Card>
      ) : null}

      {/* Проекты */}
      {projects.isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2">
          <Skeleton className="h-28" />
          <Skeleton className="h-28" />
        </div>
      ) : projects.data && projects.data.length > 0 ? (
        <div className="grid gap-4 sm:grid-cols-2">
          {projects.data.map(({ project, message_count, last_activity }) => (
            <Link key={project.id} href={`/projects/${project.id}`}>
              <Card interactive className="h-full">
                <CardContent>
                  <h3 className="h5 text-foreground">{project.name}</h3>
                  {project.description ? (
                    <p className="mt-2 line-clamp-2 text-14 text-muted-foreground">
                      {project.description}
                    </p>
                  ) : null}
                  <div className="mt-4 flex items-center gap-4 text-12 text-muted-foreground">
                    <span className="flex items-center gap-1.5">
                      <MessageSquare className="h-3.5 w-3.5" />
                      {message_count} сообщений
                    </span>
                    <span>{formatRelative(last_activity)}</span>
                  </div>
                </CardContent>
              </Card>
            </Link>
          ))}
        </div>
      ) : (
        <Card>
          <EmptyState
            icon={LayoutGrid}
            title="Пока нет ни одного проекта"
            description="Создайте проект и опишите Alex задачу — он разберётся и подключит нужных специалистов."
            action={
              <Button onClick={() => createProject.mutate()}>
                <Plus className="h-4 w-4" />
                Создать проект
              </Button>
            }
          />
        </Card>
      )}
    </div>
  );
}

function StatCard({
  label,
  value,
  hint,
  icon,
  alarming = false,
}: {
  label: string;
  value: string;
  hint: string;
  icon?: React.ReactNode;
  alarming?: boolean;
}) {
  return (
    <Card>
      <CardContent className="py-4">
        <div className="flex items-center justify-between">
          <span className="font-mono text-12 uppercase tracking-[0.08em] text-muted-foreground">
            {label}
          </span>
          {icon}
        </div>
        <p
          className={cn(
            "mt-2 font-heading text-24 font-bold uppercase tracking-[-0.01em]",
            alarming ? "text-destructive" : "text-foreground",
          )}
        >
          {value}
        </p>
        <p className="mt-0.5 text-12 text-muted-foreground">{hint}</p>
      </CardContent>
    </Card>
  );
}
