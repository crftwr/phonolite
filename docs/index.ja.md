---
layout: default
tagline: 2画面携帯ゲーム機のためのポケット音楽スタジオ
description: "Phonolite は、Retroid Pocket Duo のための無料・オープンソースの音楽トラッカーです。タッチでもボタンでも曲を作れて、そのまま2つの画面でライブ演奏できます。"
lead: Retroid Pocket Duo で曲を書き、音色を作り、ライブで演奏できます。上画面には鳴っている音楽がそのまま映り、下画面は指で触って操作します。
download: APK をダウンロード
requires: 無料・オープンソース。Android 10 以降
releases: すべてのリリース
hero_alt: Retroid Pocket Duo で動く Phonolite。上画面で曲が再生され、下画面にエディタが表示されている
---

## 空の曲から、ライブ演奏まで

<video controls preload="none" playsinline poster="{{ '/images/poster-ja.jpg' | relative_url }}" src="{{ '/video/demo-ja.mp4' | relative_url }}" width="1280" height="720"></video>

聞こえる音はすべて、画面に映っているタッチとボタン操作だけで入力したものです。

## 作る

Phonolite は「トラッカー」と呼ばれる種類の作曲ソフトです。16ステップのフレーズを並べてチェーンに、チェーンを並べて8トラックの曲にします。ステップは数値で打ち込むことも、指で描くこともできます。

<div class="shots">
<figure><img src="{{ '/images/song.png' | relative_url }}" alt="SONG 画面。チェーンの番号が8列に並ぶ" loading="lazy" width="1280" height="960"><figcaption><b>ソング</b>　1列が1トラックです。番号を2回タッチすると中に入り、1ステップの単位までたどれます。</figcaption></figure>
<figure><img src="{{ '/images/draw.png' | relative_url }}" alt="ピアノロールに描いた音符" loading="lazy" width="1280" height="960"><figcaption><b>描く</b>　音符はピアノロールに、音の強さやエフェクトは棒グラフに、指でなぞって入力します。</figcaption></figure>
<figure><img src="{{ '/images/inst.png' | relative_url }}" alt="音色を決めるスライダー" loading="lazy" width="1280" height="960"><figcaption><b>音色</b>　パルス、ノコギリ波、FM、スーパーソウ、歌う声、キック、スネア、ハットの8種類のシンセに、フィルターとリバーブが付いています。</figcaption></figure>
</div>

## 演奏する

<div class="shots">
<figure><img src="{{ '/images/keys.png' | relative_url }}" alt="2オクターブの鍵盤" loading="lazy" width="1280" height="960"><figcaption><b>鍵盤</b>　2オクターブ。REC を押しておくと、弾いた音が拍に揃って曲に書き込まれます。</figcaption></figure>
<figure><img src="{{ '/images/drums.png' | relative_url }}" alt="ドラムパッド" loading="lazy" width="1280" height="960"><figcaption><b>ドラム</b>　ループに合わせてパッドを叩くと、1周ごとに音が重なっていきます。</figcaption></figure>
<figure><img src="{{ '/images/fx.png' | relative_url }}" alt="ライブエフェクトの XY パッド" loading="lazy" width="1280" height="960"><figcaption><b>エフェクト</b>　リピート、フィルター、クラッシュ、ゲート、エコーを、選んだトラックに XY パッドでかけます。</figcaption></figure>
</div>

## 見る

<div class="shots">
<figure><img src="{{ '/images/top.jpg' | relative_url }}" alt="上画面。動く映像の上に曲、波形、各トラック、レベルが表示されている" loading="lazy" width="1920" height="1080"><figcaption>上画面には、曲の全体、各トラックの音符、波形が、音に合わせて表示されます。背景には、音楽に反応する5種類の映像のどれかを流せます。</figcaption></figure>
</div>

## そのほかの特長

- **25曲を収録。** シンセウェーブやチップチューンから、ハウス、ドラムンベース、テクノまで。聴くだけでなく、中身を見て作り変えられます。
- **タッチでもボタンでも。** すべての操作がタッチでできます。ボタンにはショートカットがあり、画面に表示されます。
- **WAV で書き出し。** 曲全体を音声ファイルとして保存し、ほかのアプリや端末で使えます。
- **元に戻す**、コピーと貼り付け、複製に対応。アプリを離れると自動で保存します。
- **揺れないリズム。** シーケンサーはオーディオエンジンの中で動くので、画面の描画に影響されません。

## インストール

1. 端末でこのページを開き、[APK をダウンロード]({{ site.repo }}/releases/download/v{{ site.version }}/Phonolite-{{ site.version }}-android.apk)します。
2. ダウンロードしたファイルを開きます。このソースからのインストールは許可されていないと表示されたら、**設定**を選んで**この提供元のアプリを許可**をオンにし、戻ってください。
3. Phonolite を起動して START を押すと、曲が始まります。ほかの曲は **MENU > SONGS**、操作の説明は **MENU > HELP** にあります。

Phonolite は Retroid Pocket Duo の2画面に合わせて作られています。1画面の端末では両方の画面を1つに並べるため、文字が小さくなります。アップデートも同じ手順で上書きインストールでき、作った曲は残ります。

Google Play でもクローズドテスト中です。[テストに参加する]({{ '/test.ja.html' | relative_url }})と、Play ストアからインストールでき、一般公開への力にもなります。

Mac でも、ソースコードから動かせます。2つのウインドウが2つの画面の代わりになります。

```sh
git clone https://github.com/crftwr/phonolite.git
cd phonolite
make venv
make run
```

すべての操作方法は [README（英語）]({{ site.repo }}#readme)にあります。不具合の報告やアイデアは [Issues]({{ site.repo }}/issues) へお寄せください。
