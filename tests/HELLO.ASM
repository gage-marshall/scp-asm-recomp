; Test program for SCP ASM 2.44
	ORG	100H
	PUT	100H

	MOV	DX,HELLO
	MOV	AH,9
	INT	33
	MOV	SI,MSG2
	CALL	PRTDM
	MOV	B,[COUNT],3
AGAIN:
	MOV	DL,"*"
	MOV	AH,2
	INT	33
	DEC	B,[COUNT]
	JNZ	AGAIN
	MOV	DX,CRLF
	MOV	AH,9
	INT	33
	INT	32		;Exit

;Print string with high bit set on last char
PRTDM:
	LODB
	MOV	DL,AL
	AND	DL,7FH
	PUSH	AX
	MOV	AH,2
	INT	33
	POP	AX
	TEST	AL,80H
	JNZ	RET
	JP	PRTDM
	RET

HELLO:	DB	"Hello from SCP ASM 2.44!",13,10,"$"
MSG2:	DM	"DM string works: "
CRLF:	DB	13,10,"$"
COUNT:	DS	1
	END
