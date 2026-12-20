// UI 문구는 언어별 파일에 모은다 (architecture.md 1절 3번).
import ko from '../locales/ko.json'

const messages: Record<string, string> = ko

export function t(key: string): string {
  return messages[key] ?? key
}
