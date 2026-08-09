/**
 * Разделы админ-панели и права, которые их открывают.
 *
 * Один список на всё приложение: по нему строится навигация админки,
 * решается, пускать ли пользователя на страницу, и показывается ли сама
 * ссылка на админ-панель в боковом меню. Настоящая проверка — на API:
 * здесь мы лишь не показываем то, чего всё равно нельзя открыть.
 */

import {
  Boxes,
  Cpu,
  Library,
  ShieldCheck,
  Users,
  Wallet,
  Wrench,
  type LucideIcon,
} from "lucide-react";

import type { Permission, User } from "./types";

export interface AdminSection {
  href: string;
  label: string;
  icon: LucideIcon;
  permission: Permission;
}

export const ADMIN_SECTIONS: AdminSection[] = [
  { href: "/admin", label: "Обзор", icon: Boxes, permission: "audit.view" },
  { href: "/admin/agents", label: "Агенты", icon: Cpu, permission: "agents.manage" },
  { href: "/admin/tools", label: "Инструменты", icon: Wrench, permission: "tools.manage" },
  { href: "/admin/models", label: "Модели", icon: Boxes, permission: "models.manage" },
  { href: "/admin/knowledge", label: "Знания", icon: Library, permission: "knowledge.manage" },
  { href: "/admin/roles", label: "Роли", icon: ShieldCheck, permission: "roles.manage" },
  { href: "/admin/users", label: "Пользователи", icon: Users, permission: "users.manage" },
  { href: "/admin/balances", label: "Балансы", icon: Wallet, permission: "billing.manage" },
];

export function hasPermission(user: User | null, permission: Permission): boolean {
  return Boolean(user?.permissions?.includes(permission));
}

/** Есть ли у пользователя доступ к админ-панели хоть в каком-то объёме. */
export function hasAdminAccess(user: User | null): boolean {
  return (user?.permissions?.length ?? 0) > 0;
}

export function allowedSections(user: User | null): AdminSection[] {
  return ADMIN_SECTIONS.filter((section) => hasPermission(user, section.permission));
}

/**
 * Раздел, которому принадлежит адрес.
 *
 * Сравнение по самому длинному совпадению: `/admin` — префикс всех
 * остальных адресов, и по простому `startsWith` любая страница считалась бы
 * «Обзором».
 */
export function sectionForPath(pathname: string): AdminSection | undefined {
  return ADMIN_SECTIONS.filter(
    (section) => pathname === section.href || pathname.startsWith(`${section.href}/`),
  ).sort((left, right) => right.href.length - left.href.length)[0];
}
