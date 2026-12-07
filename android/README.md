# 여우 계단 Android 앱

`../index.html` 게임을 WebView로 감싼 APK입니다. 인터넷 없이 실행됩니다.

- 설치 파일: `dist/fox-stairs.apk` (Android 7.0 이상)
- 다시 빌드: `python3 build.py` (Python 3 + Pillow, JDK 17 이상 필요. Android SDK는 필요 없음)

## 설치 방법
1. `fox-stairs.apk`를 휴대폰으로 옮깁니다.
2. 파일을 눌러 설치합니다. "출처를 알 수 없는 앱" 경고가 나오면 그 앱(파일 관리자, 브라우저 등)의 설치를 허용합니다.

## 서명 키
처음 빌드할 때 `release.p12`가 만들어집니다(git에는 올리지 않음).
같은 키로 빌드해야 이미 설치한 앱 위에 업데이트할 수 있으니, 이 파일을 잘 보관하세요.

## 글꼴
Jua 글꼴(Woowahan Brothers, SIL Open Font License 1.1)을 앱에 포함했습니다.
