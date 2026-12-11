import { HttpClient } from '@angular/common/http';
import { inject, Injectable } from '@angular/core';
import { Observable } from 'rxjs';

export interface ChatHistoryMessage {
  role: 'user' | 'assistant';
  content: string;
}

export interface ChatReply {
  message: string;
}

@Injectable({ providedIn: 'root' })
export class ChatApiService {
  private readonly http = inject(HttpClient);
  private readonly endpoint = 'http://127.0.0.1:8000/api/chat';

  sendMessage(messages: ChatHistoryMessage[]): Observable<ChatReply> {
    return this.http.post<ChatReply>(this.endpoint, { messages });
  }
}
