# Privacy notice

Version 1, 25 December 2026. This notice describes the Windows, Linux and macOS version of Study Monitor.

## In short

- The camera works only during a study session or a camera check that somebody starts.
- Images are analysed in the memory of this computer. The application does not save or send photos, video or sound.
- Nobody is recognised. The application creates no face template and no profile that identifies a person.
- The results stay in a file on this computer.

## For the student

During a session the camera checks whether you are at your desk and whether a phone, book or laptop is visible. It does not record a video. You can see in the application what was estimated, and you may ask your parent to correct a mistake. The estimate can be wrong.

## What is stored

- Name and icon of the student, the study schedule and daily goals.
- Start, end and length of sessions, breaks and absence, and the estimated activity: reading, writing, computer, phone, looking away.
- Questions shown on screen and whether they were answered.
- Corrections by the parent with the reason entered, and a list of changes made in parent mode.
- If entered: the e-mail address and phone number of the parent, mail server settings, and the messages prepared for them.
- Camera settings and the marked study area. A hash of the parent password and of the recovery code, not the password itself.
- A technical log without images.

The mail password is kept in the password store of the operating system.

## Where it is stored and who can read it

On Windows the data is in `%LOCALAPPDATA%\StudyMonitor`. The file is not encrypted. Anybody who uses the same Windows account can read or delete it. Give the student a separate account if that matters.

## What leaves this computer

- **Nothing by default.**
- **E-mail**, only after a parent has set it up: name, date, goal and counted time of a completed day go to the parent through the chosen mail server.
- **WhatsApp**, only when somebody presses the button: the same text and the phone number go to WhatsApp through the browser. Nothing is sent before it is confirmed there.
- **Usage metrics to Google**, only with separate permission. The detection library MediaPipe can report to Google how often and how fast it runs, the type of input such as video, and the operating system and version. Google also receives the internet address, as with any connection. According to Google, images are not included. Google handles this under its own [privacy policy](https://policies.google.com/privacy). The permission can be changed at any time in parent mode.
- **Installation**: the program parts and detection models are downloaded from the Python Package Index and Google. They receive the internet address.

The application contains no advertising, no cookies and no analytics of its own.

## How long it is kept

A new installation deletes records after 365 days. In parent mode, tab Security and data, this can be set to 90, 180 or 365 days or switched off. Backups that a parent saves elsewhere are not deleted by the application.

## Your choices

In parent mode, tab Security and data, a parent can:

- save a copy of all data, and export reports from the report screens;
- delete all data, including automatic copies, logs and the stored mail password;
- withdraw the consent; the application then closes and does not use the camera until consent is given again.

Names, times and goals can be corrected in parent mode.

## Legal position

Use by a family at home for itself is a purely personal or household activity (GDPR, Article 2(2)(c) and recital 18). Because the data stays on this computer, the maker of the application does not receive it.

In the Netherlands children under 16 cannot give valid consent themselves; a parent or guardian does so. Explain to the child what the application does before the first session. Other people who may come into view should know about the camera as well.

Do not use the application at a school, for examinations or at work without a separate legal assessment. Other rules apply there, including the GDPR in full and the EU AI Act.

Complaints about the handling of personal data can be sent to the Dutch data protection authority, the [Autoriteit Persoonsgegevens](https://www.autoriteitpersoonsgegevens.nl).
