"use client";

/**
 * Вход по одноразовому коду на email.
 *
 * Два шага в одном экране: ввод адреса → ввод кода. Пароля нет — это и
 * требование продукта, и более безопасная схема (нечего украсть и подобрать).
 */

import { ArrowLeft, Loader2, Mail } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input, Label } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";
import { useSession } from "@/lib/store";

type Step = "email" | "code";

const RESEND_TIMEOUT_SECONDS = 60;

export default function LoginPage() {
  const router = useRouter();
  const setUser = useSession((state) => state.setUser);
  const setCompanies = useSession((state) => state.setCompanies);

  const [step, setStep] = useState<Step>("email");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [loading, setLoading] = useState(false);
  const [cooldown, setCooldown] = useState(0);
  const codeInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (cooldown <= 0) return;
    const timer = setTimeout(() => setCooldown((value) => value - 1), 1000);
    return () => clearTimeout(timer);
  }, [cooldown]);

  useEffect(() => {
    if (step === "code") codeInputRef.current?.focus();
  }, [step]);

  const requestCode = async (event?: React.FormEvent) => {
    event?.preventDefault();
    if (!email.includes("@")) {
      toast.error("Укажите корректный адрес электронной почты");
      return;
    }

    setLoading(true);
    try {
      await api.auth.requestCode(email);
      setStep("code");
      setCooldown(RESEND_TIMEOUT_SECONDS);
      toast.success("Код отправлен на почту");
    } catch (error) {
      toast.error(error instanceof ApiError ? error.message : "Не удалось отправить код");
    } finally {
      setLoading(false);
    }
  };

  const verifyCode = async (event: React.FormEvent) => {
    event.preventDefault();
    setLoading(true);
    try {
      const { user, is_new_user } = await api.auth.verifyCode(email, code);
      setUser(user);

      const companies = await api.companies.list();
      setCompanies(companies);

      const needsOnboarding = is_new_user || companies.length === 0;
      router.replace(needsOnboarding ? "/onboarding" : "/dashboard");
    } catch (error) {
      toast.error(error instanceof ApiError ? error.message : "Не удалось войти");
      setCode("");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen">
      {/* Левая половина — смысловая: что это за продукт. */}
      <aside className="hidden w-1/2 flex-col justify-between bg-secondary p-12 text-secondary-foreground lg:flex">
        <div className="flex items-center gap-2.5">
          <div className="flex h-10 w-10 items-center justify-center rounded-sm bg-primary font-heading text-18 font-extrabold text-primary-foreground">
            R
          </div>
          <span className="font-heading text-18 font-bold uppercase tracking-[-0.01em]">
            R-Accelerator
          </span>
        </div>

        <div className="max-w-md">
          <h1 className="h2">
            Команда AI-консультантов, которая работает над вашим бизнесом
          </h1>
          <p className="mt-5 text-16 opacity-80">
            Alex разбирается в задаче и привлекает нужных специалистов: аналитиков рынка,
            финансистов, маркетологов, продуктологов. Вы видите каждый шаг работы.
          </p>
          <ul className="mt-8 space-y-3 text-14 opacity-80">
            {[
              "Диалог, а не форма: объясните задачу своими словами",
              "30+ специализированных агентов под разные направления",
              "Прозрачный процесс работы в реальном времени",
              "Готовые документы: бизнес-план, стратегия, финмодель",
            ].map((item) => (
              <li key={item} className="flex items-start gap-2.5">
                <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-primary" />
                {item}
              </li>
            ))}
          </ul>
        </div>

        <p className="font-mono text-12 uppercase tracking-[0.08em] opacity-60">
          Rocketmind · бизнес-консалтинг
        </p>
      </aside>

      {/* Правая половина — действие. */}
      <main className="flex w-full items-center justify-center px-6 lg:w-1/2">
        <div className="w-full max-w-sm">
          <div className="mb-8 flex items-center gap-2.5 lg:hidden">
            <div className="flex h-10 w-10 items-center justify-center rounded-sm bg-primary font-heading text-18 font-extrabold text-primary-foreground">
              R
            </div>
            <span className="font-heading text-18 font-bold uppercase tracking-[-0.01em]">
              R-Accelerator
            </span>
          </div>

          {step === "email" ? (
            <form onSubmit={requestCode}>
              <h2 className="h3">Вход в систему</h2>
              <p className="mb-6 mt-2 text-14 text-muted-foreground">
                Введите рабочую почту — мы отправим код для входа. Пароль не нужен.
              </p>

              <Label htmlFor="email">Электронная почта</Label>
              <Input
                id="email"
                type="email"
                autoComplete="email"
                autoFocus
                placeholder="you@company.com"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                required
              />

              <Button type="submit" size="lg" className="mt-5 w-full" disabled={loading}>
                {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Mail className="h-4 w-4" />}
                Получить код
              </Button>
            </form>
          ) : (
            <form onSubmit={verifyCode}>
              <button
                type="button"
                onClick={() => setStep("email")}
                className="link-cta mb-4"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                Изменить адрес
              </button>

              <h2 className="h3">Введите код</h2>
              <p className="mb-6 mt-2 text-14 text-muted-foreground">
                Мы отправили шестизначный код на <strong>{email}</strong>
              </p>

              <Label htmlFor="code">Код из письма</Label>
              <Input
                id="code"
                ref={codeInputRef}
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={6}
                placeholder="000000"
                value={code}
                onChange={(event) => setCode(event.target.value.replace(/\D/g, ""))}
                className="h-12 text-center font-caption text-24 tracking-[0.3em]"
                required
              />

              <Button
                type="submit"
                size="lg"
                className="mt-5 w-full"
                disabled={loading || code.length < 4}
              >
                {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
                Войти
              </Button>

              <button
                type="button"
                onClick={() => requestCode()}
                disabled={cooldown > 0 || loading}
                className="mt-4 w-full text-center font-mono text-12 uppercase tracking-[0.08em] text-muted-foreground transition-colors duration-fast ease-standard hover:text-foreground disabled:opacity-40"
              >
                {cooldown > 0 ? `Отправить повторно через ${cooldown} с` : "Отправить код повторно"}
              </button>
            </form>
          )}
        </div>
      </main>
    </div>
  );
}
