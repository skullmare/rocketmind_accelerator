"use client";

/**
 * Дашборд: проекты компании, её баланс и расход за месяц.
 *
 * Проект можно убрать двумя способами, и это разные вещи: архив прячет его
 * из работы, сохраняя переписку, а удаление уничтожает её насовсем. Поэтому
 * архив доступен любому участнику, а удаление требует подтверждения.
 *
 * Архив — отдельный список, а не подмешивание к активным проектам: это
 * разные режимы работы. Кнопка переключает список и всегда называет то,
 * что покажет, а не то, что показано сейчас.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  ArchiveRestore,
  LayoutGrid,
  MessageSquare,
  Plus,
  Trash2,
  Wallet,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { useCurrentCompany } from "@/lib/store";
import type { Project, ProjectStatus } from "@/lib/types";
import { cn, formatRelative, formatRub } from "@/lib/utils";

export default function DashboardPage() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const current = useCurrentCompany();
  const companyId = current?.company.id;
  const canWrite = current?.role !== "viewer";

  const [status, setStatus] = useState<ProjectStatus>("active");
  const showingArchive = status === "archived";

  const projects = useQuery({
    queryKey: ["projects", companyId, status],
    queryFn: () => api.projects.list(companyId!, status),
    enabled: Boolean(companyId),
  });

  const refreshProjects = () => void queryClient.invalidateQueries({ queryKey: ["projects"] });

  const archive = useMutation({
    mutationFn: (projectId: string) => api.projects.archive(projectId),
    onSuccess: () => {
      toast.success("Проект отправлен в архив");
      refreshProjects();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const restore = useMutation({
    mutationFn: (projectId: string) => api.projects.restore(projectId),
    onSuccess: () => {
      toast.success("Проект возвращён в работу");
      refreshProjects();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const remove = useMutation({
    mutationFn: (projectId: string) => api.projects.remove(projectId),
    onSuccess: () => {
      toast.success("Проект удалён");
      refreshProjects();
    },
    onError: (error: Error) => toast.error(error.message),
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
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            onClick={() => setStatus(showingArchive ? "active" : "archived")}
          >
            {showingArchive ? (
              <ArchiveRestore className="h-4 w-4" />
            ) : (
              <Archive className="h-4 w-4" />
            )}
            {showingArchive ? "Активные проекты" : "Архивные проекты"}
          </Button>
          <Button onClick={() => createProject.mutate()} disabled={createProject.isPending}>
            <Plus className="h-4 w-4" />
            Новый проект
          </Button>
        </div>
      </div>

      {/* Баланс и расход: тарифов нет, работу ограничивает только баланс */}
      {balance.data ? (
        <div className="mb-8 grid gap-4 sm:grid-cols-2">
          <StatCard
            label="Баланс компании"
            value={formatRub(balance.data.amount_rub)}
            hint={
              balance.data.amount_rub > 0
                ? "списывается за работу агентов"
                : "пополните баланс, чтобы продолжить работу"
            }
            icon={<Wallet className="h-4 w-4 text-muted-foreground" />}
            alarming={balance.data.amount_rub <= 0}
          />
          <StatCard
            label="Расход за 30 дней"
            value={formatRub(summary.data?.cost_rub ?? 0)}
            hint={`${summary.data?.calls ?? 0} вызовов агентов`}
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

      {/* Проекты: активные или архивные — по выбранному режиму */}
      {projects.isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2">
          <Skeleton className="h-28" />
          <Skeleton className="h-28" />
        </div>
      ) : projects.data && projects.data.length > 0 ? (
        <div className="grid gap-4 sm:grid-cols-2">
          {projects.data.map(({ project, message_count, last_activity }) => (
            <ProjectCard
              key={project.id}
              project={project}
              messageCount={message_count}
              lastActivity={last_activity}
              canManage={canWrite}
              pending={archive.isPending || restore.isPending || remove.isPending}
              onArchive={() => archive.mutate(project.id)}
              onRestore={() => restore.mutate(project.id)}
              onRemove={() => remove.mutate(project.id)}
            />
          ))}
        </div>
      ) : showingArchive ? (
        <Card>
          <EmptyState
            icon={Archive}
            title="В архиве пусто"
            description="Сюда попадают проекты, убранные из работы. Переписка в них сохраняется, и любой можно вернуть."
            action={
              <Button variant="outline" onClick={() => setStatus("active")}>
                <ArchiveRestore className="h-4 w-4" />
                Активные проекты
              </Button>
            }
          />
        </Card>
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

/**
 * Карточка проекта.
 *
 * Кнопки управления лежат рядом с заголовком, а не внутри ссылки: иначе
 * попытка заархивировать проект открывала бы его.
 */
function ProjectCard({
  project,
  messageCount,
  lastActivity,
  canManage,
  pending,
  onArchive,
  onRestore,
  onRemove,
}: {
  project: Project;
  messageCount: number;
  lastActivity: string;
  canManage: boolean;
  pending: boolean;
  onArchive: () => void;
  onRestore: () => void;
  onRemove: () => void;
}) {
  const archived = project.status === "archived";
  const [confirmOpen, setConfirmOpen] = useState(false);

  return (
    <Card className="h-full">
      <CardContent>
        <div className="flex items-start justify-between gap-2">
          <Link href={`/projects/${project.id}`} className="min-w-0 flex-1">
            <h3 className="h5 truncate text-foreground hover:underline">{project.name}</h3>
          </Link>
          {archived ? (
            <Badge variant="neutral" size="sm">
              в архиве
            </Badge>
          ) : null}
        </div>

        {project.description ? (
          <p className="mt-2 line-clamp-2 text-14 text-muted-foreground">
            {project.description}
          </p>
        ) : null}

        <div className="mt-4 flex items-center justify-between gap-3">
          <div className="flex items-center gap-4 text-12 text-muted-foreground">
            <span className="flex items-center gap-1.5">
              <MessageSquare className="h-3.5 w-3.5" />
              {messageCount} сообщений
            </span>
            <span>{formatRelative(lastActivity)}</span>
          </div>

          {canManage ? (
            <div className="flex shrink-0 items-center gap-1">
              <Button
                variant="ghost"
                size="icon-sm"
                disabled={pending}
                onClick={archived ? onRestore : onArchive}
                aria-label={archived ? "Вернуть проект в работу" : "Архивировать проект"}
                title={archived ? "Вернуть в работу" : "В архив"}
              >
                {archived ? (
                  <ArchiveRestore className="h-3.5 w-3.5" />
                ) : (
                  <Archive className="h-3.5 w-3.5" />
                )}
              </Button>
              <Button
                variant="ghost"
                size="icon-sm"
                disabled={pending}
                onClick={() => setConfirmOpen(true)}
                aria-label="Удалить проект"
                title="Удалить"
              >
                <Trash2 className="h-3.5 w-3.5" />
              </Button>

              <ConfirmDialog
                open={confirmOpen}
                onOpenChange={setConfirmOpen}
                title={`Удалить проект «${project.name}»?`}
                description="Вместе с проектом исчезнет вся переписка с Alex и результаты работы агентов. Действие необратимо. Загруженные файлы останутся файлами компании."
                confirmLabel="Удалить проект"
                destructive
                pending={pending}
                onConfirm={() => {
                  setConfirmOpen(false);
                  onRemove();
                }}
              />
            </div>
          ) : null}
        </div>
      </CardContent>
    </Card>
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
