import { Component, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { RouterOutlet } from '@angular/router';

type ChatRole = 'assistant' | 'user';

interface ChatMessage {
  id: number;
  role: ChatRole;
  text: string;
  time: string;
}

@Component({
  imports: [FormsModule, RouterOutlet],
  selector: 'app-root',
  styleUrl: './app.scss',
  templateUrl: './app.html',
})
export class App {
  protected readonly draft = signal('');
  protected readonly messages = signal<ChatMessage[]>([
    {
      id: 1,
      role: 'assistant',
      text: 'Hi! I’m your Indian market assistant. Ask me about a stock, an option chain, or a market concept.',
      time: 'Just now',
    },
  ]);

  protected readonly suggestions = [
    'Show me the NIFTY 50 option chain',
    'What is open interest?',
    'Explain a covered call',
  ];

  protected sendMessage(text = this.draft()): void {
    const message = text.trim();
    if (!message) return;

    const now = new Intl.DateTimeFormat('en-IN', {
      hour: '2-digit',
      minute: '2-digit',
    }).format(new Date());

    this.messages.update((items) => [
      ...items,
      { id: Date.now(), role: 'user', text: message, time: now },
      {
        id: Date.now() + 1,
        role: 'assistant',
        text: 'Your message is ready. The FastAPI connection will be added here next.',
        time: now,
      },
    ]);
    this.draft.set('');
  }

  protected onInput(event: Event): void {
    this.draft.set((event.target as HTMLTextAreaElement).value);
  }
}
