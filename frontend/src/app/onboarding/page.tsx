"use client";

/**
 * Онбординг: компания → профиль → первый проект.
 *
 * Это не бюрократия, а сбор бизнес-контекста: всё, что здесь введено,
 * попадает в контекст Alex и его команды. Поэтому шагов ровно три и каждый
 * объясняет, зачем нужен.
 */

import { ArrowRight, Building2, Loader2, Rocket, UserRound } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input, Label, Textarea } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";
import { useSession } from "@/lib/store";
import { cn } from "@/lib/utils";

const STEPS = [
  { key: "company", title: "Компания", icon: Building2 },
  { key: "profile", title: "О вас", icon: UserRound },
  { key: "project", title: "Первый проект", icon: Rocket },
] as const;

const INDUSTRIES = [
  "Технологии / SaaS",
  "Розничная торговля",
  "Услуги B2B",
  "Производство",
  "Образование",
  "Медицина",
  "Финансы",
  "Общественное питание",
  "Строительство",
  "Другое",
];

const STAGES = [
  "Только идея",
  "Прототип / MVP",
  "Первые продажи",
  "Стабильная выручка",
  "Масштабирование",
];

export default function OnboardingPage() {
  const router = useRouter();
  const setCompanies = useSession((state) => state.setCompanies);
  const setCurrentCompany = useSession((state) => state.setCurrentCompany);

  const [stepIndex, setStepIndex] = useState(0);
  const [loading, setLoading] = useState(false);
  const [companyId, setCompanyId] = useState<string | null>(null);

  const [company, setCompany] = useState({
    name: "",
    industry: "",
    stage: "",
    description: "",
  });
  const [profile, setProfile] = useState({ full_name: "", position: "", about: "" });
  const [project, setProject] = useState({ name: "", first_message: "" });

  const submitCompany = async () => {
    if (!company.name.trim()) {
      toast.error("Укажите название компании");
      return;
    }
    setLoading(true);
    try {
      const created = await api.companies.create({
        name: company.name,
        industry: company.industry || undefined,
        stage: company.stage || undefined,
        description: company.description || undefined,
        my_position: profile.position || undefined,
      });
      setCompanyId(created.id);
      setCurrentCompany(created.id);
      setStepIndex(1);
    } catch (error) {
      toast.error(error instanceof ApiError ? error.message : "Не удалось создать компанию");
    } finally {
      setLoading(false);
    }
  };

  const submitProfile = async () => {
    setLoading(true);
    try {
      await api.auth.updateProfile({
        full_name: profile.full_name || undefined,
        about: profile.about || undefined,
      });
      if (companyId && profile.position) {
        await api.companies.update(companyId, {});
      }
      setStepIndex(2);
    } catch (error) {
      toast.error(error instanceof ApiError ? error.message : "Не удалось сохранить профиль");
    } finally {
      setLoading(false);
    }
  };

  const submitProject = async () => {
    if (!companyId) return;
    if (!project.name.trim()) {
      toast.error("Назовите проект");
      return;
    }

    setLoading(true);
    try {
      const created = await api.projects.create(companyId, {
        name: project.name,
        first_message: project.first_message.trim() || undefined,
      });
      await api.auth.completeOnboarding();
      setCompanies(await api.companies.list());
      router.replace(`/projects/${created.id}`);
    } catch (error) {
      toast.error(error instanceof ApiError ? error.message : "Не удалось создать проект");
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-ink-50 py-10 dark:bg-ink-950">
      <div className="mx-auto w-full max-w-2xl px-6">
        <div className="mb-8 flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand font-bold text-ink-900">
            R
          </div>
          <span className="text-lg font-semibold">R-Accelerator</span>
        </div>

        {/* Индикатор шагов */}
        <ol className="mb-8 flex items-center gap-3">
          {STEPS.map((step, index) => (
            <li key={step.key} className="flex flex-1 items-center gap-3">
              <div
                className={cn(
                  "flex h-9 w-9 shrink-0 items-center justify-center rounded-lg transition-colors",
                  index <= stepIndex
                    ? "bg-brand text-ink-900"
                    : "bg-ink-200 text-ink-500 dark:bg-ink-800",
                )}
              >
                <step.icon className="h-4 w-4" />
              </div>
              <span
                className={cn(
                  "hidden text-sm font-medium sm:block",
                  index <= stepIndex ? "text-ink-900 dark:text-white" : "text-ink-400",
                )}
              >
                {step.title}
              </span>
              {index < STEPS.length - 1 ? (
                <span
                  className={cn(
                    "h-px flex-1",
                    index < stepIndex ? "bg-brand" : "bg-ink-200 dark:bg-ink-800",
                  )}
                />
              ) : null}
            </li>
          ))}
        </ol>

        <div className="rounded-2xl border border-ink-200 bg-white p-7 dark:border-ink-800 dark:bg-ink-900">
          {stepIndex === 0 ? (
            <section>
              <h1 className="text-xl font-semibold">Расскажите о компании</h1>
              <p className="mb-6 mt-1.5 text-sm text-ink-500">
                Эти данные Alex использует как контекст: без них советы будут общими.
              </p>

              <div className="space-y-4">
                <div>
                  <Label htmlFor="company-name">Название компании *</Label>
                  <Input
                    id="company-name"
                    autoFocus
                    value={company.name}
                    onChange={(event) => setCompany({ ...company, name: event.target.value })}
                    placeholder="ООО «Ромашка»"
                  />
                </div>

                <div className="grid gap-4 sm:grid-cols-2">
                  <div>
                    <Label htmlFor="industry">Отрасль</Label>
                    <select
                      id="industry"
                      value={company.industry}
                      onChange={(event) =>
                        setCompany({ ...company, industry: event.target.value })
                      }
                      className="h-10 w-full rounded-lg border border-ink-200 bg-white px-3 text-sm dark:border-ink-700 dark:bg-ink-900"
                    >
                      <option value="">Не указана</option>
                      {INDUSTRIES.map((item) => (
                        <option key={item} value={item}>
                          {item}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <Label htmlFor="stage">Стадия бизнеса</Label>
                    <select
                      id="stage"
                      value={company.stage}
                      onChange={(event) => setCompany({ ...company, stage: event.target.value })}
                      className="h-10 w-full rounded-lg border border-ink-200 bg-white px-3 text-sm dark:border-ink-700 dark:bg-ink-900"
                    >
                      <option value="">Не указана</option>
                      {STAGES.map((item) => (
                        <option key={item} value={item}>
                          {item}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div>
                  <Label htmlFor="description">Чем занимается компания</Label>
                  <Textarea
                    id="description"
                    rows={3}
                    value={company.description}
                    onChange={(event) =>
                      setCompany({ ...company, description: event.target.value })
                    }
                    placeholder="Что продаёте, кому и чем отличаетесь от конкурентов"
                  />
                </div>
              </div>

              <Button className="mt-6 w-full" size="lg" onClick={submitCompany} disabled={loading}>
                {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
                Продолжить
                <ArrowRight className="h-4 w-4" />
              </Button>
            </section>
          ) : null}

          {stepIndex === 1 ? (
            <section>
              <h1 className="text-xl font-semibold">Расскажите о себе</h1>
              <p className="mb-6 mt-1.5 text-sm text-ink-500">
                Alex учитывает вашу роль и опыт, когда предлагает решения.
              </p>

              <div className="space-y-4">
                <div>
                  <Label htmlFor="full-name">Как к вам обращаться</Label>
                  <Input
                    id="full-name"
                    autoFocus
                    value={profile.full_name}
                    onChange={(event) =>
                      setProfile({ ...profile, full_name: event.target.value })
                    }
                    placeholder="Алексей Иванов"
                  />
                </div>

                <div>
                  <Label htmlFor="position">Ваша роль в компании</Label>
                  <Input
                    id="position"
                    value={profile.position}
                    onChange={(event) => setProfile({ ...profile, position: event.target.value })}
                    placeholder="Основатель, коммерческий директор, продакт-менеджер…"
                  />
                </div>

                <div>
                  <Label htmlFor="about">Немного о вас и вашем опыте</Label>
                  <Textarea
                    id="about"
                    rows={4}
                    value={profile.about}
                    onChange={(event) => setProfile({ ...profile, about: event.target.value })}
                    placeholder="Чем занимались раньше, в чём сильны, что уже пробовали в этом бизнесе"
                  />
                </div>
              </div>

              <div className="mt-6 flex gap-3">
                <Button variant="outline" size="lg" onClick={() => setStepIndex(2)}>
                  Пропустить
                </Button>
                <Button className="flex-1" size="lg" onClick={submitProfile} disabled={loading}>
                  {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
                  Продолжить
                  <ArrowRight className="h-4 w-4" />
                </Button>
              </div>
            </section>
          ) : null}

          {stepIndex === 2 ? (
            <section>
              <h1 className="text-xl font-semibold">Создайте первый проект</h1>
              <p className="mb-6 mt-1.5 text-sm text-ink-500">
                Проект — это рабочий чат с Alex по конкретной задаче.
              </p>

              <div className="space-y-4">
                <div>
                  <Label htmlFor="project-name">Название проекта *</Label>
                  <Input
                    id="project-name"
                    autoFocus
                    value={project.name}
                    onChange={(event) => setProject({ ...project, name: event.target.value })}
                    placeholder="Запуск нового направления"
                  />
                </div>

                <div>
                  <Label htmlFor="first-message">С чего начнём?</Label>
                  <Textarea
                    id="first-message"
                    rows={5}
                    value={project.first_message}
                    onChange={(event) =>
                      setProject({ ...project, first_message: event.target.value })
                    }
                    placeholder="Опишите задачу, проблему или цель своими словами. Например: «Хочу выйти на рынок доставки готовой еды в городе-миллионнике. Бюджет 3 млн рублей. С чего начать?»"
                  />
                  <p className="mt-1.5 text-xs text-ink-400">
                    Можно оставить пустым и написать Alex позже.
                  </p>
                </div>
              </div>

              <Button className="mt-6 w-full" size="lg" onClick={submitProject} disabled={loading}>
                {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
                Начать работу
                <ArrowRight className="h-4 w-4" />
              </Button>
            </section>
          ) : null}
        </div>
      </div>
    </div>
  );
}
