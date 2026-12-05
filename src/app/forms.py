import re
import unicodedata

from django import forms

# Caractères attendus dans les champs courts. Les apostrophes et les accents sont indispensables (N'Guessan, Aïcha).
NOM = re.compile(r"(?:[^\W\d_]|[ '’.\-])+")
ORGANISATION = re.compile(r"(?:[^\W_]|[ '’.\-&(),/«»\"+:°#!?])+")
TELEPHONE = re.compile(r'[0-9 +.\-()/]+')
INTERDITS_TEXTE = re.compile(r'[<>{}\[\]`|\\]')


def _caracteres(motif, message):
    def verifier(valeur):
        if valeur and not motif.fullmatch(unicodedata.normalize('NFC', valeur)):
            raise forms.ValidationError(message)
    return verifier


valider_nom = _caracteres(NOM, "Lettres, espaces, apostrophes, points et traits d'union uniquement.")
valider_organisation = _caracteres(ORGANISATION, 'Ce champ contient des caractères non autorisés.')
valider_telephone = _caracteres(TELEPHONE, 'Chiffres, espaces et + - . ( ) / uniquement.')


def valider_texte(valeur):
    if INTERDITS_TEXTE.search(valeur or ''):
        raise forms.ValidationError('Les caractères < > { } [ ] ` | \\ ne sont pas acceptés.')

CHOIX = [
    ('volontaire', 'Devenir volontaire'),
    ('leadership', 'Rejoindre UCIV Leadership'),
    ('competences', 'Proposer mes compétences'),
]

COMPETENCES = [
    'Communication', 'Graphisme', 'Audiovisuel', 'Photographie', 'Formation',
    'Événementiel', 'Ressources humaines', 'Gestion de projet', 'Numérique',
    'Développement web', 'Autre',
]

# Pas de Cercle des leaders (cercle fermé, demande étudiée par le bureau exécutif) ni de Programme universitaire (les
# universités ne passent pas par ce formulaire) : ils ne sont pas proposés ici.
POLE_GROUPES = [
    ('Pôle', [('espace-transversal', 'Espace transversal')]),
    ('Programmes', [('jeune-porteur-idee', "Jeunes porteurs d'idée")]),
]
POLES = [choix for _, choix_groupe in POLE_GROUPES for choix in choix_groupe]


class EngagementForm(forms.Form):
    nom = forms.CharField(label='Nom et prénom', max_length=120, validators=[valider_nom])
    email = forms.EmailField(label='Adresse e-mail', max_length=254)
    telephone = forms.CharField(label='Téléphone (WhatsApp)', max_length=30, required=False,
                                validators=[valider_telephone])
    choix = forms.ChoiceField(label='Je souhaite', choices=CHOIX, widget=forms.RadioSelect)
    pole = forms.ChoiceField(
        label='Je choisis', required=False,
        choices=[('', 'Choisis ton pôle ou ton programme')] + POLES,
    )
    groupes_pole = POLE_GROUPES      # pour la liste groupée du gabarit
    structure = forms.CharField(label='Mon université ou ma structure', max_length=160, required=False,
                                validators=[valider_organisation])
    conditions = forms.BooleanField(
        label="Je comprends que les conditions d'adhésion et de cotisation de mon pôle ou programme me seront envoyées après la validation de ma candidature.",
        required=False,
    )
    competences = forms.MultipleChoiceField(
        label='Mes domaines de compétences', required=False,
        choices=[(c, c) for c in COMPETENCES], widget=forms.CheckboxSelectMultiple,
    )
    competence_autre = forms.CharField(label='Ta compétence', max_length=120, required=False, validators=[valider_texte])
    message = forms.CharField(label="Ce que tu as envie d'apporter", required=False,
                              max_length=2000, widget=forms.Textarea, validators=[valider_texte])
    # Champ piège : invisible pour les personnes, rempli par les robots.
    site_web = forms.CharField(required=False)

    def clean_site_web(self):
        if self.cleaned_data.get('site_web'):
            raise forms.ValidationError('Envoi refusé.')
        return ''

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('choix') == 'leadership':
            if not cleaned.get('pole'):
                self.add_error('pole', 'Choisis ton pôle ou ton programme.')
            if not cleaned.get('conditions'):
                self.add_error(
                    'conditions',
                    "Merci de confirmer que tu as compris que les conditions d'adhésion et de cotisation te seront envoyées après validation.",
                )
        else:
            # Ces champs ne concernent que les candidatures à UCIV Leadership.
            cleaned['pole'] = ''
            cleaned['structure'] = ''
            cleaned['conditions'] = False

        # Les domaines de compétences ne sont demandés que dans l'Espace transversal (ou pour « Proposer mes compétences ») :
        # ailleurs, le bloc est caché dans le formulaire et ce qui aurait pu y rester n'est pas enregistré.
        if cleaned.get('choix') == 'competences' or (cleaned.get('choix') == 'leadership'
                                                      and cleaned.get('pole') == 'espace-transversal'):
            competences = list(cleaned.get('competences') or [])
            if 'Autre' in competences:
                autre = (cleaned.get('competence_autre') or '').strip()
                if autre:
                    competences[competences.index('Autre')] = f'Autre : {autre}'
                else:
                    self.add_error('competence_autre', 'Précise ta compétence.')
            cleaned['competences'] = competences
        else:
            cleaned['competences'] = []
        cleaned['competence_autre'] = ''
        return cleaned


TYPES_COLLABORATION = [
    'Partenariats institutionnels', 'Partenariats techniques', 'Partenariats financiers',
    'Sponsoring', 'Mécénat', 'Collaborations sur des programmes', 'Formations',
    'Opportunités de stage', 'Opportunités professionnelles', 'Projets communs',
]


class PartenariatForm(forms.Form):
    nom = forms.CharField(label='Nom et prénom', max_length=120, validators=[valider_nom])
    organisation = forms.CharField(label='Organisation', max_length=160, validators=[valider_organisation])
    email = forms.EmailField(label='Adresse e-mail', max_length=254)
    telephone = forms.CharField(label='Téléphone', max_length=30, required=False, validators=[valider_telephone])
    type_collaboration = forms.ChoiceField(
        label='Type de collaboration envisagée', choices=[(t, t) for t in TYPES_COLLABORATION],
    )
    message = forms.CharField(label='Présentation et idée de collaboration', max_length=3000,
                              widget=forms.Textarea, validators=[valider_texte])
    # Champ piège : invisible pour les personnes, rempli par les robots.
    site_web = forms.CharField(required=False)

    def clean_site_web(self):
        if self.cleaned_data.get('site_web'):
            raise forms.ValidationError('Envoi refusé.')
        return ''


OBJETS = [
    'Devenir volontaire', 'Programme', 'UCIV Leadership', 'Partenariat',
    'Proposition de compétences', 'Presse-média', 'Autre',
]


class ContactForm(forms.Form):
    nom = forms.CharField(label='Nom et prénom', max_length=120, validators=[valider_nom])
    email = forms.EmailField(label='Adresse e-mail', max_length=254)
    telephone = forms.CharField(label='Téléphone', max_length=30, required=False, validators=[valider_telephone])
    organisation = forms.CharField(label='Organisation', max_length=160, required=False, validators=[valider_organisation])
    objet = forms.ChoiceField(label='Objet', choices=[(o, o) for o in OBJETS])
    message = forms.CharField(label='Message', max_length=3000, widget=forms.Textarea, validators=[valider_texte])
    # Champ piège : invisible pour les personnes, rempli par les robots.
    site_web = forms.CharField(required=False)

    def clean_site_web(self):
        if self.cleaned_data.get('site_web'):
            raise forms.ValidationError('Envoi refusé.')
        return ''


class NewsletterForm(forms.Form):
    email = forms.EmailField(label='Votre adresse e-mail', max_length=254)
    # Champ piège : invisible pour les personnes, rempli par les robots.
    site_web = forms.CharField(required=False)

    def clean_site_web(self):
        if self.cleaned_data.get('site_web'):
            raise forms.ValidationError('Envoi refusé.')
        return ''
