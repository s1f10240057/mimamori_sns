# 実装計画: 提出済みお題からアルバムへの遷移機能

## 1. 目的
お題設定画面（「出したお題」リスト）において、見守り対象の相手がすでに写真を提出したお題のタイトルをクリックした際、アルバムページ（タイムライン）の該当ポストへ直接スクロール遷移・ハイライト表示できるようにする。

---

## 2. 現状分析と理想の状態

### 現状 (As-Is)
- **API (`getNotificationAPI`)**:
  - レスポンスとして `id`, `notify_at`, `task_theme`, `task_ended` (画像URL), `skipped`, `done` を返却しているが、紐づく写真の `photo_id` は返していない。
- **お題一覧表示 (`setting.html`)**:
  - `createItem()` 内で `ns-item-theme` は単なる `<span>` 要素として静的テキストが表示されている。
  - 提出済みかどうかに関わらず、クリック可能なリンクになっていない。
- **アルバムページ (`timeline.html`)**:
  - 各写真カード (`.mm-card`) に一意の要素ID（HTML ID）が付与されていないため、外部から特定ポストへのアンカーリンクジャンプ（`#photo-XXX`）ができない。

### 理想の状態 (To-Be)
- **API**:
  - 写真が提出されている場合、その写真のID (`photo_id`) をレスポンスに含める。
- **お題一覧表示**:
  - 相手が写真を提出済み（`photo_id` が存在）の場合、お題タイトルをクリック可能なリンク（`<a>`）として描画する。
  - リンクをクリックすると、アルバムページ内の該当写真の位置へ遷移する（例: `/mimamori/timeline/#photo-123`）。
  - 未提出やスキップされたお題は今まで通り通常のテキスト表示のままとする。
- **アルバムページ**:
  - 各写真カードに `id="photo-{{ item.id }}"` を付与し、アンカーリンクで直接スクロールできるようにする。
  - 固定ヘッダーに隠れないよう `scroll-margin-top` を指定し、`:target` 擬似クラスによって該当ポストが一時的にハイライトされるようにして視認性を高める。

---

## 3. 提案される変更点

### 変更対象ファイル一覧
1. `src/notifications/views.py` (APIレスポンスの拡張)
2. `src/mimamori/templates/notifications/setting.html` (お題リストのリンク化)
3. `src/mimamori/templates/mimamori/timeline.html` (写真カードへのアンカーID付与)
4. `src/mimamori/static/mimamori/css/setting.css` (リンクのスタイリング)
5. `src/mimamori/static/mimamori/css/timeline.css` (ターゲット時のハイライト・スクロール余白設定)

---

### 具体的な変更内容

#### 1. `src/notifications/views.py` (`getNotificationAPI`)
`notificationLst` の要素に `photo_id` を追加する。

```python
response_data = {
    "success": True,
    "notificationLst": [{
        "id": i.id,
        "notify_at": i.notify_at.astimezone(tz),
        "task_theme": i.task_theme,
        "task_ended": i.task_ended.image.url if i.task_ended else None,
        "photo_id": i.task_ended_id,  # 追加: 提出済み写真のID
        "skipped": i.skipped_at is not None,
        "done": i.task_ended_id is not None or i.skipped_at is not None,
    } for i in qs],
}
```

#### 2. `src/mimamori/templates/notifications/setting.html`
- タイムラインのベースURLを取得・定義。
  ```javascript
  const timelineBaseUrl = "{% url 'mimamori:timeline' %}";
  ```
- `createItem` 内で、`i.photo_id` が存在する場合はリンク要素を作成。
  ```javascript
  let theme;
  if (i.photo_id) {
    theme = document.createElement("a");
    theme.className = "ns-item-theme ns-item-theme-link";
    theme.href = `${timelineBaseUrl}#photo-${i.photo_id}`;
    theme.textContent = i.task_theme || "（テーマなし）";
    theme.title = "アルバムの該当ポストを見る";
  } else {
    theme = document.createElement("span");
    theme.className = "ns-item-theme";
    theme.textContent = i.task_theme || "（テーマなし）";
  }
  ```

#### 3. `src/mimamori/templates/mimamori/timeline.html`
タイムラインの写真カードにID属性を追加。

```html
{% for item in photos %}
<div class="mm-card mm-card-clip" id="photo-{{ item.id }}">
  <!-- 既存のカードコンテンツ -->
</div>
{% endfor %}
```

#### 4. `src/mimamori/static/mimamori/css/setting.css`
リンク表示時のスタイルを追加。

```css
.ns-item-theme-link {
  color: var(--mm-color-primary, #0284c7);
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
  transition: opacity 0.15s ease;
}
.ns-item-theme-link:hover {
  opacity: 0.75;
}
```

#### 5. `src/mimamori/static/mimamori/css/timeline.css`
アンカー遷移時のスクロール位置調整とハイライトアニメーションを追加。

```css
.mm-card-clip {
  scroll-margin-top: 5rem; /* 上部ナビゲーションバーの高さ分のマージン */
}

/* アンカーで指定されたポストのハイライト表示 */
.mm-card:target {
  box-shadow: 0 0 0 3px #0284c7, 0 4px 12px rgba(2, 132, 199, 0.25);
  animation: target-highlight 2s ease-out;
}

@keyframes target-highlight {
  0% {
    transform: scale(1.02);
  }
  100% {
    transform: scale(1);
  }
}
```

---

## 4. 検証計画

### テストシナリオ
1. **未提出のお題**:
   - お題一覧に表示されている未提出のお題タイトルが、リンクにならず通常テキスト（クリック不可）のままであることを確認。
2. **スキップされたお題**:
   - スキップされたお題（`skipped = true`, `photo_id = null`）が、リンクにならず通常テキストのままであることを確認。
3. **写真提出済みのお題**:
   - 相手が写真投稿を完了したお題のタイトルが下線付きリンクになっていることを確認。
   - タイトルをクリックした際、`/mimamori/timeline/#photo-<ID>` に遷移することを確認。
   - アルバムページ上で該当の写真カードまでスムーズにスクロールされ、上部バーに隠れず正しく表示されることを確認。
   - 該当カードにハイライトエフェクトが適用されることを確認。
4. **複数ペア・権限の動作**:
   - ペア以外の写真や別ユーザーの写真へのリンクが不正に動作しないこと（timelineビュー側の既存フィルターで制御されていること）を確認。

---

## 5. リスク評価と対策

- **副作用・リスク**:
  - `i.task_ended_id` は `NotificationSetting` モデルの既存外部キーであるため、DBへの追加クエリやスキーマ変更（マイグレーション）は一切不要。パフォーマンスへの悪影響はありません。
  - タイトルが長い場合にリンクのデザインが崩れないよう、既存の `word-break: break-all;` が効いていることを担保します。
  - タイムライン上に該当の写真が存在しない場合（万が一写真のみが削除された場合など）でも、ページ遷移自体は正常に行われ、ハッシュが存在しない要素として扱われるだけでエラーにはなりません。
