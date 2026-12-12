# Dictionnaire de Données — *Transaction Forecast* (Hackathon 2 Jours)

## 1. Vue d'ensemble
Ce dossier (`student_pack/`) fournit un jeu de données **100 % synthétique et anonymisé** (aucune donnée personnelle, aucun PAN, aucune transaction individuelle), modélisant les flux d'un switch monétique interbancaire et de 5 établissements connectés en Algérie (réseaux CIB et Edahabia).

- **Format** : CSV UTF-8, séparateur virgule `,`.
- **Fuseau horaire** : `Africa/Algiers` (`UTC+1` fixe toute l'année, sans changement d'heure), horodatage ISO 8601.
- **Unité monétaire** : Dinar Algérien (`DZD`), montants décimaux au format bancaire `.00` (ex. `5000.00`, `2400.00`, `10000.00`).
- **Historique fourni** : du `2025-01-01 00:00` au `2026-10-31 23:00` (22 mois au pas horaire).
- **Évaluation** : le mois de **novembre 2026** (`2026-11-01 00:00` → `2026-11-30 23:00`, 720 heures) est réservé au jury ; les fichiers calendrier et événements déclarés couvrent déjà cette période. Pensez à réserver une partie de l'historique fourni comme jeu de test interne pour évaluer vos modèles avant de produire vos prévisions finales.

---

## 2. Description des fichiers

### 2.1. `banks.csv`
Référentiel des 5 établissements anonymisés (`BNK_01` à `BNK_05`).
- `bank_id`, `bank_name`, `bank_type` (`publique grande`, `publique`, `privée`, `postale`), `card_network` (`CIB`, `EDAHABIA`).
- `estimated_active_cards`, `gab_count`, `tpe_count`, `branch_count` : ordres de grandeur du parc actif.
- `capacity_tx_per_hour` : capacité nominale indicative du frontal d'autorisation (transactions/heure, tous canaux confondus).
- `primary_regions` : régions principales d'implantation (`Centre`, `Est`, `Ouest`, `Sud`).
- `launch_TPE`, `launch_GAB`, `launch_ECOMMERCE`, `launch_MOBILE`, `launch_GUICHET` : dates de mise en service de chaque canal.

### 2.2. `users.csv`
Comptes fonctionnels fictifs pour la gestion des rôles et l'isolation multi-banques (1 administrateur central, 1 administrateur et 2 utilisateurs par établissement).
- `user_id`, `role` (`administrateur_central`, `administrateur_banque`, `utilisateur_banque`), `bank_id` (vide pour l'administrateur central), `full_name`, `email`, `created_at`.

### 2.3. `transactions_hourly_train.csv`
Séries horaires agrégées par établissement, canal et type d'opération (`2025-01-01 00:00` → `2026-10-31 23:00`).
- `timestamp_hour` : début de la tranche horaire (ISO 8601 `UTC+1`).
- `bank_id` : identifiant de l'établissement.
- `channel` :
  - `GAB` : retraits sur Distributeurs / Guichets Automatiques de Billets ;
  - `TPE` : paiements de proximité sur Terminaux de Paiement Électronique commerçants ;
  - `ECOMMERCE` : paiements sur web-marchands et portails en ligne (CIB / Edahabia) ;
  - `MOBILE` : opérations sur applications bancaires/postales et switch mobile interbancaire (virements, factures, QR Code) ;
  - `GUICHET` : opérations cartes assistées sur terminaux TPE-PinPad en agence bancaire ou bureau de poste (*Cash Advance* et retraits au-delà du plafond GAB).
- `tx_type` : catégorie fonctionnelle d'opération agrégée :
  - `RETRAIT` : retraits espèces (`GAB`, `GUICHET`) ;
  - `ACHAT` : paiements commerçants proximité, web-marchands, billetterie, recharges et QR Code (`TPE`, `ECOMMERCE`, `MOBILE`) ;
  - `TRANSFERT` : virements de compte à compte / P2P (`MOBILE`) ;
  - `PAIEMENT_FACTURE` : factures récurrentes (télécom, énergie, eau), assurances et échéances (`ECOMMERCE`, `MOBILE`) ;
  - `AUTRE` : frais administratifs, timbres fiscaux, inscriptions et services divers (`ECOMMERCE`, `MOBILE`).
- `tx_count` : nombre total de demandes d'autorisation reçues (entier ≥ 0, ou vide si mesure manquante).
- `approved_count` : nombre d'opérations acceptées.
- `declined_count` : nombre d'opérations refusées (`approved_count + declined_count = tx_count`, refus métier et techniques confondus).
- `amount_dzd` : montant total en Dinars Algériens des opérations **acceptées uniquement** (format décimal bancaire `.00`, ex. `5000.00`, `2400.00`, `7200.00`).

> *Note :* l'historique reflète les conditions réelles d'exploitation d'un switch et des systèmes bancaires (mesures manquantes, doublons d'export, maintenances, incidents). Une exploration approfondie des données est recommandée avant la modélisation.

### 2.4. `calendar_events.csv`
Calendrier centralisé des événements nationaux et régionaux (`2025-01-01` → `2026-12-31`).
- `event_id`, `title`, `category`, `start_datetime`, `end_datetime`, `scope`, `channels_concerned`, `expected_impact` (`faible`/`moyen`/`élevé`), `description`, `source`, `validation_status` (`confirmé`/`estimé`/`proposé`), `confidence_level` (`[0, 1]`), `responsible_user`.

### 2.5. `declared_events.csv`
Événements opérationnels déclarés par les banques (`2025-01-01` → `2026-11-30`).
- `declared_event_id`, `bank_id`, `created_by`, `title`, `event_type`, `start_datetime`, `end_datetime`, `channels_concerned`, `declared_impact` (`faible`/`moyen`/`élevé`), `description`, `declared_at`.
- `visibility` : `publié_immédiatement`, `soumis_validation` ou `organisation_uniquement` (strictement confidentiel à la banque émettrice).
- `validation_status` : `approuvé`, `rejeté` ou `en_attente`.
- `validated_by`, `validated_at` : acteur et horodatage de la décision de gouvernance.

### 2.6. `event_audit_log.csv`
Journal de traçabilité des créations (`CREATE`), modifications (`UPDATE`), validations (`APPROVE`) et rejets (`REJECT`) portant sur `calendar_events.csv` et `declared_events.csv`.
- `audit_id`, `entity_type`, `entity_id`, `action`, `actor_user_id`, `action_timestamp`, `field_changed`, `old_value`, `new_value`, `comment`.

### 2.7. `peak_labels_train.csv`
Étiquettes historiques partielles de pics et anomalies connus sur la période d'entraînement.
- `label_id`, `start_datetime`, `end_datetime`, `bank_id` (vide = national), `channel`, `label_type` (`pic_événement`, `baisse_événement`, `pic_inexpliqué`, `incident_baisse`, `maintenance`), `linked_event_id`.

---

## 3. Règles métier (§7 & §9 du cahier des charges)
- **Pic de volume vs saturation technique** : aucune métrique technique temps réel (latence, taux d'erreur, CPU) n'est fournie dans ce pack. En l'absence de ces métriques, les alertes doivent impérativement parler de **« pic de volume attendu »** et non affirmer qu'une infrastructure sera saturée.
- **Isolation multi-banques** : un utilisateur rattaché à une banque ne doit jamais accéder aux données ni aux événements `organisation_uniquement` d'une autre banque.
