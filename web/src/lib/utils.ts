import { clsx, type ClassValue } from 'clsx';
import { twMerge } from 'tailwind-merge';

/** 合并 Tailwind 类名：后者覆盖前者的同类工具类，避免条件拼接时互相打架。 */
export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
