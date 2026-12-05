import re

from django import template
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe

from .. import protection

register = template.Library()


@register.simple_tag(takes_context=True)
def jeton_formulaire(context):
    """Champ caché des formulaires publics : l'heure d'affichage, signée (voir app/protection.py). Après une erreur de saisie,
    le jeton d'origine est conservé : corriger vite un champ ne doit pas passer pour un robot."""
    requete = context.get('request')
    ancien = requete.POST.get('jeton_envoi', '') if requete is not None and requete.method == 'POST' else ''
    valeur = ancien if protection.age_du_jeton(ancien) is not None else protection.jeton()
    return format_html('<input type="hidden" name="jeton_envoi" value="{}">', valeur)


@register.filter
def corps_article(texte):
    """Met en forme le texte d'un article (échappé, sans HTML libre).

    Blocs séparés par une ligne vide :
    « !! » chapô, « ## » sous-titre, « > » citation (la ligne « — Nom » suivante est la signature),
    lignes « - » liste de points, sinon paragraphe.
    """
    html = []
    for bloc in re.split(r'\n\s*\n', (texte or '').strip()):
        lignes = [ligne.strip() for ligne in bloc.splitlines() if ligne.strip()]
        if not lignes:
            continue
        premiere = lignes[0]
        if premiere.startswith('!! '):
            html.append(format_html('<p class="art-chapo">{}</p>', premiere[3:]))
        elif premiere.startswith('## '):
            html.append(format_html('<h2>{}</h2>', premiere[3:]))
        elif premiere.startswith('>'):
            citation = ' '.join(ligne.lstrip('> ').strip() for ligne in lignes if ligne.startswith('>'))
            signature = next((ligne for ligne in lignes if ligne.startswith('—')), '')
            html.append(format_html(
                '<blockquote class="art-citation"><p>{}</p>{}</blockquote>', citation,
                format_html('<cite>{}</cite>', signature) if signature else '',
            ))
        elif premiere.startswith('- '):
            points = format_html_join('', '<li>{}</li>', ((ligne[2:],) for ligne in lignes if ligne.startswith('- ')))
            html.append(format_html('<ul class="art-points">{}</ul>', points))
        else:
            html.append(format_html('<p>{}</p>', ' '.join(lignes)))
    return mark_safe('\n'.join(html))


@register.filter
def crochets(texte):
    """Échappe le texte et signale les passages [entre crochets] à compléter (pages légales)."""
    morceaux = re.split(r'(\[[^\]]+\])', texte or '')
    return mark_safe(''.join(
        format_html('<span class="a-completer">{}</span>', m) if m.startswith('[') and m.endswith(']')
        else format_html('{}', m)
        for m in morceaux if m
    ))


@register.filter
def get_item(dictionnaire, cle):
    """Valeur d'un dictionnaire pour une clé variable : {{ d|get_item:cle }}."""
    return dictionnaire.get(cle) if dictionnaire else None


@register.inclusion_tag('app/includes/_formes_uciv.html')
def formes_hero(cle):
    """Formes UCIV décoratives d'un hero, d'après content.FORMES_HEROS[cle] (positions de la maquette)."""
    from app import content

    formes = content.FORMES_HEROS.get(cle, {})

    def styles(liste):
        return [f'--x: {x}; --y: {y}; --w: {w}; --h: {h}; --r: {r}; --c: {c}' for x, y, w, h, r, c in liste]

    return {'desktop': styles(formes.get('desktop', [])), 'mobile': styles(formes.get('mobile', []))}
