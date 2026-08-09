"use client";

/**
 * Неотправленный текст первого сообщения проекта.
 *
 * Онбординг спрашивает задачу до того, как выясняется, что баланс пуст.
 * Терять набранный текст нельзя — это единственное, что человек написал
 * своими словами, — поэтому он переезжает в поле ввода проекта.
 *
 * Чтение черновика намеренно не удаляет его: читают во время рендера, а
 * рендер может повториться. Черновик убирается явным вызовом — когда
 * сообщение действительно ушло. Хранилище сессионное: закрытие вкладки
 * заканчивает историю.
 */

const KEY_PREFIX = "raccel-draft:";

function key(projectId: string): string {
  return KEY_PREFIX + projectId;
}

export function saveDraft(projectId: string, text: string): void {
  if (typeof window === "undefined" || !text) return;
  try {
    window.sessionStorage.setItem(key(projectId), text);
  } catch {
    // Приватный режим браузера запрещает запись — черновик не критичен.
  }
}

export function readDraft(projectId: string): string {
  if (typeof window === "undefined") return "";
  try {
    return window.sessionStorage.getItem(key(projectId)) ?? "";
  } catch {
    return "";
  }
}

export function clearDraft(projectId: string): void {
  if (typeof window === "undefined") return;
  try {
    window.sessionStorage.removeItem(key(projectId));
  } catch {
    // Нечего чистить — черновика и не было.
  }
}
