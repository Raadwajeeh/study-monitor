# Privacyverklaring

Versie 1, 25 december 2026. Deze verklaring gaat over de versie van Study Monitor voor Windows, Linux en macOS.

## Kort

- De camera werkt alleen tijdens een studiesessie of een cameracontrole die iemand zelf start.
- Beelden worden geanalyseerd in het geheugen van deze computer. De app bewaart of verstuurt geen foto's, video of geluid.
- Niemand wordt herkend. De app maakt geen gezichtssjabloon en geen profiel waarmee iemand te identificeren is.
- De resultaten blijven in een bestand op deze computer.

## Voor de leerling

Tijdens een sessie kijkt de camera of je aan je bureau zit en of er een telefoon, boek of laptop te zien is. Er wordt geen video opgenomen. Je kunt in de app zien wat er is geschat en je mag je ouder vragen om een fout te verbeteren. De schatting kan fout zijn.

## Wat wordt bewaard

- Naam en icoon van de leerling, het studieschema en de dagdoelen.
- Begin, einde en duur van sessies, pauzes en afwezigheid, en de geschatte activiteit: lezen, schrijven, computer, telefoon, wegkijken.
- Vragen op het scherm en of ze zijn beantwoord.
- Correcties door de ouder met de ingevulde reden, en een lijst van wijzigingen in de oudermodus.
- Indien ingevuld: het e-mailadres en telefoonnummer van de ouder, instellingen van de mailserver en de berichten die daarvoor zijn klaargezet.
- Camera-instellingen en het aangegeven studiegebied. Een hash van het ouderwachtwoord en van de herstelcode, niet het wachtwoord zelf.
- Een technisch logboek zonder beelden.

Het mailwachtwoord staat in de wachtwoordopslag van het besturingssysteem.

## Waar het staat en wie het kan lezen

Op Windows staan de gegevens in `%LOCALAPPDATA%\StudyMonitor`. Het bestand is niet versleuteld. Iedereen die hetzelfde Windows-account gebruikt, kan het lezen of verwijderen. Geef de leerling een eigen account als dat van belang is.

## Wat deze computer verlaat

- **Standaard niets.**
- **E-mail**, alleen nadat een ouder dit heeft ingesteld: naam, datum, doel en getelde tijd van een voltooide dag gaan via de gekozen mailserver naar de ouder.
- **WhatsApp**, alleen als iemand op de knop drukt: dezelfde tekst en het telefoonnummer gaan via de browser naar WhatsApp. Er wordt niets verstuurd voordat dit daar is bevestigd.
- **Gebruiksstatistieken naar Google**, alleen met aparte toestemming. De detectiebibliotheek MediaPipe kan aan Google doorgeven hoe vaak en hoe snel zij werkt, het soort invoer zoals video, en het besturingssysteem met versie. Google ontvangt ook het internetadres, zoals bij elke verbinding. Volgens Google zitten er geen beelden bij. Google verwerkt dit volgens het eigen [privacybeleid](https://policies.google.com/privacy). De toestemming is op elk moment te wijzigen in de oudermodus.
- **Installatie**: programmaonderdelen en detectiemodellen worden gedownload van de Python Package Index en Google. Zij ontvangen het internetadres.

De app bevat geen reclame, geen cookies en geen eigen statistieken.

## Hoe lang het wordt bewaard

Een nieuwe installatie verwijdert gegevens na 365 dagen. In de oudermodus, tabblad Beveiliging en gegevens, is dit in te stellen op 90, 180 of 365 dagen of uit te zetten. Back-ups die een ouder elders opslaat, worden niet door de app verwijderd.

## Uw keuzes

In de oudermodus, tabblad Beveiliging en gegevens, kan een ouder:

- een kopie van alle gegevens opslaan, en rapporten exporteren vanuit de rapportschermen;
- alle gegevens verwijderen, ook automatische kopieën, logboeken en het opgeslagen mailwachtwoord;
- de toestemming intrekken; de app sluit dan en gebruikt de camera pas weer na nieuwe toestemming.

Namen, tijden en doelen zijn in de oudermodus te corrigeren.

## Juridische positie

Gebruik door een gezin thuis, voor zichzelf, is een zuiver persoonlijke of huishoudelijke activiteit (AVG, artikel 2 lid 2 onder c en overweging 18). Omdat de gegevens op deze computer blijven, ontvangt de maker van de app ze niet.

In Nederland kunnen kinderen jonger dan 16 jaar zelf geen geldige toestemming geven; dat doet een ouder of verzorger. Leg het kind vóór de eerste sessie uit wat de app doet. Ook anderen die in beeld kunnen komen, moeten van de camera weten.

Gebruik de app niet op school, bij examens of op het werk zonder aparte juridische beoordeling. Daar gelden andere regels, waaronder de volledige AVG en de Europese AI-verordening.

Klachten over de omgang met persoonsgegevens kunnen naar de [Autoriteit Persoonsgegevens](https://www.autoriteitpersoonsgegevens.nl).
