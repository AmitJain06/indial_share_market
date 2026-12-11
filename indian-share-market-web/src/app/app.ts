import { Component, inject, signal } from '@angular/core';
import { HttpErrorResponse } from '@angular/common/http';
import { FormsModule } from '@angular/forms';
import { RouterOutlet } from '@angular/router';
import { MarkdownComponent } from 'ngx-markdown';
import { finalize } from 'rxjs';
import { ChatApiService } from './chat-api.service';

type ChatRole = 'assistant' | 'user';

interface ChatMessage {
  id: number;
  role: ChatRole;
  text: string;
  time: string;
}

@Component({
  imports: [FormsModule, MarkdownComponent, RouterOutlet],
  selector: 'app-root',
  styleUrl: './app.scss',
  templateUrl: './app.html',
})
export class App {
  private readonly chatApi = inject(ChatApiService);

  protected readonly draft = signal('');
  protected readonly isSending = signal(false);
  protected readonly error = signal('');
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
    if (!message || this.isSending()) return;

    const now = new Intl.DateTimeFormat('en-IN', {
      hour: '2-digit',
      minute: '2-digit',
    }).format(new Date());

    this.messages.update((items) => [
      ...items,
      { id: Date.now(), role: 'user', text: message, time: now },
    ]);
    this.draft.set('');
    this.error.set('');
    this.isSending.set(true);

    const chatHistory = this.messages().map(({ role, text }) => ({
      role,
      content: text,
    }));

    this.chatApi
      .sendMessage(chatHistory)
      .pipe(finalize(() => this.isSending.set(false)))
      .subscribe({
        next: (reply) => {
          const responseTime = new Intl.DateTimeFormat('en-IN', {
            hour: '2-digit',
            minute: '2-digit',
          }).format(new Date());
          this.messages.update((items) => [
            ...items,
            {
              id: Date.now() + 1,
              role: 'assistant',
              text: reply.message,
              time: responseTime,
            },
          ]);
        },
        error: (error: HttpErrorResponse) => {
          if (error.status === 0) {
            this.error.set(
              'Could not connect to the chat API at http://127.0.0.1:8000. Start FastAPI from the indian_share_market_api folder and check its terminal for startup errors.',
            );
            return;
          }

          const detail = error.error?.detail;
          this.error.set(
            typeof detail === 'string'
              ? `Chat API error (${error.status}): ${detail}`
              : `Chat API returned HTTP ${error.status}. Check the FastAPI terminal for details.`,
          );
        },
      });
  }

  protected startNewChat(): void {
    if (this.isSending()) return;
    this.messages.set([
      {
        id: Date.now(),
        role: 'assistant',
        text: 'Hi! I’m your Indian market assistant. Ask me about a stock, an option chain, or a market concept.',
        time: 'Just now',
      },
    ]);
    this.draft.set('');
    this.error.set('');
  }

  protected onComposerKeydown(event: KeyboardEvent): void {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      this.sendMessage();
    }
  }

  protected onInput(event: Event): void {
    this.draft.set((event.target as HTMLTextAreaElement).value);
  }
}
