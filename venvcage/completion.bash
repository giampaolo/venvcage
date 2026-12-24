_venvcage() {
    local cur=${COMP_WORDS[COMP_CWORD]}
    local words=
    if [ "$COMP_CWORD" -eq 1 ]; then
        words="install uninstall sync list show check clean"
        words+=" run shell completion"
    elif [[ "${COMP_WORDS[1]}" = @(install|uninstall|show) ]]; then
        compopt -o dirnames
    elif [ "${COMP_WORDS[1]}" = clean ]; then
        words="--all"
        compopt -o dirnames
    elif [[ "${COMP_WORDS[1]}" = @(run|shell) ]]; then
        local cmd=${COMP_WORDS[1]}
        local first=2
        if [ "${COMP_WORDS[2]}" = --project ]; then
            first=4
        fi
        if [ "$COMP_CWORD" -eq 3 ] && [ "$first" -eq 4 ]; then
            compopt -o dirnames
        elif [ "$COMP_CWORD" -ne 2 ] && [ "$cmd" = shell ]; then
            :
        elif [ "$cmd" = run ] && [ "$COMP_CWORD" -gt "$first" ]; then
            compopt -o default
        elif [ "$cmd" = shell ] || [[ "$cur" = -* ]]; then
            words="--project"
        else
            mapfile -t COMPREPLY < <(compgen -c -- "$cur")
            return
        fi
    elif [ "${COMP_WORDS[1]}" = sync ]; then
        words="--dry-run"
    elif [ "${COMP_WORDS[1]}" = completion ]; then
        words="bash --install"
    fi
    mapfile -t COMPREPLY < <(compgen -W "$words" -- "$cur")
}
complete -F _venvcage venvcage
