"use client";

/** Дашборд: проекты компании и текущее потребление. */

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
import { formatCost, formatRelative } from "@/lib/utils";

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

  const usage = useQuery({
    queryKey: ["usage", companyId],
    queryFn: () => api.companies.usage(companyId!),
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
          <h1 className="text-2xl font-semibold text-ink-900 dark:text-white">
            {current?.company.name}
          </h1>
          <p className="mt-1 text-sm text-ink-500">
            Каждый проект — отдельный рабочий диалог с Alex и его командой.
          </p>
        </div>
        <Button onClick={() => createProject.mutate()} disabled={createProject.isPending}>
          <Plus className="h-4 w-4" />
          Новый проект
        </Button>
      </div>

      {/* Потребление */}
      {usage.data ? (
        <div className="mb-8 grid gap-4 sm:grid-cols-3">
          <StatCard
            label="Тариф"
            value={usage.data.plan.toUpperCase()}
            hint={`${usage.data.projects} из ${usage.data.limits.max_projects} проектов`}
          />
          <StatCard
            label="Запусков в этом месяце"
            value={String(usage.data.runs_this_month)}
            hint={`осталось ${usage.data.runs_left}`}
          />
          <StatCard
            label="Расход на AI"
            value={formatCost(usage.data.cost_this_month_usd)}
            hint={`бюджет ${formatCost(usage.data.limits.max_cost_usd_per_month)}`}
            icon={<Wallet className="h-4 w-4 text-ink-400" />}
          />
        </div>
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
              <Card className="h-full transition-colors hover:border-brand">
                <CardContent>
                  <h3 className="font-medium text-ink-900 dark:text-white">{project.name}</h3>
                  {project.description ? (
                    <p className="mt-1 line-clamp-2 text-sm text-ink-500">{project.description}</p>
                  ) : null}
                  <div className="mt-4 flex items-center gap-4 text-xs text-ink-400">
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
}: {
  label: string;
  value: string;
  hint: string;
  icon?: React.ReactNode;
}) {
  return (
    <Card>
      <CardContent className="py-4">
        <div className="flex items-center justify-between">
          <span className="text-xs uppercase tracking-wide text-ink-400">{label}</span>
          {icon}
        </div>
        <p className="mt-1.5 text-2xl font-semibold text-ink-900 dark:text-white">{value}</p>
        <p className="mt-0.5 text-xs text-ink-500">{hint}</p>
      </CardContent>
    </Card>
  );
}
