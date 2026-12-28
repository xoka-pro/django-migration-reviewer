# Run from the root of the repository, after `make setup`: vhs docs/demo.tape
Output docs/demo.gif
Set FontSize 18
Set Width 1200
Set Height 760
Set Padding 24
Set TypingSpeed 40ms
Type "cat demo/shop/migrations/0003_order_reference_index.py" Enter
Sleep 4s
Type "clear" Enter
Type "make demo 2>/dev/null | less +/0003_order" Enter
Sleep 7s
Down@150ms 32
Sleep 6s
Type "q"
Sleep 500ms
